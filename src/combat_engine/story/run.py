"""Playing a module: one scene at a time, with the party carried between them.

The campaign loop. `story/__init__.py` fields one fight and `Party` already
survives several; this is what decides which fight, what happens between them,
and when the adventure is over.

## One step at a time, deliberately

`step` plays exactly one scene and returns. It does not loop, because three
different callers need to be in charge of the loop and none of them can be
written in terms of another: `--no-dm` prints and reads a menu, the model
narrates and calls tools between scenes (#794), and a headless run plays
straight through for an instrument. A `play` that owned the loop would have to
grow a callback for each of them.

## Where the seeds come from

Every scene derives its own stream from the campaign seed and the scene id --
`Random(f"{seed}:{module}:{scene}")`, the key shape `Party.of` already uses. So
a campaign replays, and **changing one scene does not move the dice in any
other**. A single stream threaded through the campaign would make adding a
conversation change the monsters in the fight after it.

## What a combat scene does not get yet

`terrain.dress` has no way to be told what sort of place a fight is in, so the
scene's `terrain` words are carried, printed, and **not yet applied**. That is
#539, whose open question is exactly this -- it offers `dress(words=)` with
"the caller says" as option (1), and this is the caller. Flagged in the step's
notes rather than silently dropped, because 54 `c.terrain()` gates in content
are waiting on it and a module that says a cellar is flooded should not look
like it worked.
"""

from __future__ import annotations

import functools
import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from random import Random
from typing import Any, Protocol

from combat_engine import chargen
from combat_engine.chargen.ready import draw_ready
from combat_engine.content.terrain import lay_named
from combat_engine.engine import Ident, Side, Team
from combat_engine.engine.cast import Cast
from combat_engine.engine.components import (
    Barrier,
    Condition,
    Conditions,
    Health,
    Initiative,
    Mods,
    Position,
    Stats,
    Trap,
)
from combat_engine.engine.ecs import World
from combat_engine.engine.events import (
    AttackRolled,
    DoorMoved,
    EnterSquare,
    Event,
    Hit,
    InitiativeRolled,
    Moved,
    MoveEnd,
    TurnEnd,
)
from combat_engine.engine.query import alive, bloodied, may_ride
from combat_engine.engine.skills import passive
from combat_engine.engine.turns import Encounter
from combat_engine.engine.types import ActionType
from combat_engine.policy import Policy, install, take_turn
from combat_engine.policy.doctrine import DoctrinePolicy

from . import (
    ADVENTURE,
    FLOOR,
    PARTY,
    POOR_SLEEP,
    WALLED,
    WAY,
    Party,
    Shape,
    Sheet,
    affliction,
    arrival_squares,
    asked,
    bands_of,
    cure,
    field_encounter,
    friends,
    gloss,
    harvest,
    heard,
    hearsay,
    journey,
    line_up,
    loot,
    over_the_wall,
    pillars_of,
    plain,
    raising,
    reached,
    sale,
    shop,
    sight,
    small_magic,
    tension,
    treasure,
    ways_through,
    wear,
)
from . import away as away_mod
from . import bars as bars_mod
from . import beat as beat_mod
from . import challenge as challenge_mod
from . import danger as danger_mod
from . import deadline as deadline_mod
from . import doors as doors_mod
from . import falls as falls_mod
from . import floors as floors_mod
from . import formation as formation_mod
from . import grip as grip_mod
from . import heights as heights_mod
from . import long as long_mod
from . import plan as plan_mod
from . import quake as quake_mod
from . import table as table_mod
from . import thrown as thrown_mod
from . import town as town_mod
from . import unaware as unaware_mod
from . import unquiet as unquiet_mod
from . import weaken as weaken_mod
from . import xp as xp_mod
from .aid import Aiding
from .battlemap import Plan
from .beat import asks_to_rest
from .cast_list import biggest, find_trap, resolve
from .challenge import Chooser, in_combat_pick, open_challenge
from .challenge import attempt as challenge_attempt
from .line import KINDS as KINDS
from .line import Line, Thing
from .module import (
    CAUGHT,
    DANGERS,
    DEPRIVATION_DC,
    DEPRIVATION_STEP,
    DEPRIVATIONS,
    EXPOSURE_HOURS,
    IN_COMBAT_ACTIONS,
    LATER,
    OVER,
    PLAIN,
    SHELTERED,
    Cost,
    Find,
    FoeSpec,
    Found,
    Gift,
    Haul,
    Module,
    Notice,
    Obstacle,
    Puzzle,
    Scene,
    Timed,
    Vignette,
)
from .module import (
    # **Aliased because `Side` is taken by the engine** -- `engine.Side` is
    # PC or enemy, and a vignette's side is a party to an argument. Two
    # unrelated meanings of one word, and this file is the only place that
    # needs both.
    Side as VignetteSide,
)
from .objective import area, field_thing, watcher
from .quits import Apart, Guest, Part, Quitting, foes_up, take_sides
from .reflavour import Dressed, Reflavour, Wave
from .reflavour import apply as apply_flavour
from .rite import Working
from .save import ANY_WANT, DEFAULT_WANTS, Campaign, Finished, Persona
from .seat import Seat, Tally, Way
from .standing import stand
from .sway import Swaying

#: A fight that has not finished by here is a grind, not a fight. The charter's
#: target is 7-8 rounds; this is the backstop, not the goal.
MAX_ROUNDS = 40

#: Where a campaign's own record goes, beside the per-fight transcripts.
#: Git-ignored, like everything in `logs/`.
def campaign_log(campaign: Campaign) -> Path:
    from combat_engine.transcript import LOGS

    return LOGS / f"{campaign.module}.campaign.jsonl"


def record_scene(campaign: Campaign, made: Step) -> str:
    """Append one scene to the campaign's record. Returns where it went.

    **Only fights were recorded and that was backwards.** `_fight` writes a
    2,000-event transcript that is already reproducible from its board seed,
    while a roleplay scene -- the part a person would actually re-read, and
    the part the model writes -- left nothing at all behind. #799.

    One line per scene rather than per beat, so a scene is a unit a reader
    can skim and `Step` goes in as it already is.
    """
    from combat_engine.transcript import LOGS

    LOGS.mkdir(parents=True, exist_ok=True)
    where = campaign_log(campaign)
    row = {
        "scene": made.scene.id,
        "kind": made.scene.kind,
        "name": made.scene.name,
        "outcome": made.outcome,
        # What the fight was judged on, so a log reads as a session rather
        # than as a list of wins. `""` for a scene that stated no objective.
        "objective": made.objective,
        "clean": made.clean,
        "next": made.next_id,
        "rounds": made.rounds,
        "surprised": made.surprised,
        "ambushed": made.ambushed,
        "stood": made.stood,
        "enemies": made.enemies,
        "transcript": made.transcript,
        "notes": made.notes,
        "party": party_line(campaign),
        "beats": beat_mod.as_json(made.played) if made.played else [],
        # The module's own text, which is what a roleplay scene *is* when
        # nobody is playing it. Carried so a log reads as a session rather
        # than as a list of outcomes.
        "lines": made.lines,
    }
    with where.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return str(where)


@dataclass
class Step:
    """What one scene did."""

    scene: Scene
    #: `"won"`, `"lost"`, `"done"` -- or `"skipped"` when nothing could be
    #: fielded. A roleplay scene is always `"done"`.
    outcome: str = "done"
    #: Where play goes next. Empty ends the module.
    next_id: str = ""
    #: Human-readable lines about what happened. The caller prints them.
    lines: list[Line] = field(default_factory=list)
    #: Things the reader should know that are not the story -- a budget clamp,
    #: a creature deferred, terrain not yet applied.
    notes: list[str] = field(default_factory=list)
    rounds: int = 0
    enemies: list[str] = field(default_factory=list)
    #: The objective kind this fight was judged on, or `""` when the scene
    #: stated none and the old win condition decided it.
    objective: str = ""
    #: The objective was met and nobody went down doing it. Recorded and not
    #: yet spent: the thing that would pay for it is the XP award, which does
    #: not exist (#967). Here now so that award has something to read.
    clean: bool = False
    #: Where the party actually stood when the fight began, in party
    #: order, read off the board after it was fielded.
    #:
    #: **Recorded because the wiring is otherwise invisible**: a driver can
    #: call `field_encounter(squares=)` directly and prove the squares
    #: work while `_fight` quietly passes none, which is exactly what a
    #: green plant showed. #994.
    stood: list[tuple[int, int]] = field(default_factory=list)
    #: How many of the opposition **actually carried SURPRISED** after
    #: `start`, counted off the board rather than from the list handed to
    #: it.
    #:
    #: **Recorded because the effect is otherwise unobservable**, which is
    #: this component's own rule: the condition lives on a board that does
    #: not outlive the fight, and all four readiness states finished the
    #: fixture fight in the same number of rounds -- so a driver asserting
    #: on the outcome could not tell a surprise round from none. #945.
    surprised: int = 0
    #: Party slots an ambush caught, as rolled; and who carried SURPRISED on
    #: the board. Two, because only the second is what happened. #1947.
    caught: list[int] = field(default_factory=list)
    ambushed: list[int] = field(default_factory=list)
    #: Who rolled Stealth for the party, what they got, and what against. #2099.
    crept: tuple[int, int, int] | None = None
    #: Somebody noticed first, and the opposition is the one caught.
    turned: bool = False
    #: The board this fight was actually built on, as `(width, height)`.
    #:
    #: **Recorded because the board does not outlive the fight**, which is
    #: the same rule as `stood`, `surprised` and `traps`: two plants --
    #: never passing the scene's room on, and laying the formation from
    #: the standard floor's corner -- both left the party on perfectly
    #: legal squares, because every square of a 6x8 chamber is also a
    #: square of a 16x12 one. #974.
    room: tuple[int, int] = (0, 0)
    #: Where the page's own pillars, trees or stones were put. #2057.
    pillars: list[tuple[int, int]] = field(default_factory=list)
    #: How many traps were actually armed on this board, counted after
    #: `start()` rather than taken from the allowance handed in.
    #:
    #: **Recorded because the effect is otherwise unobservable**, which is
    #: this component's own rule and the reason `stood` and `surprised`
    #: exist: the board does not outlive the fight, so a plant that made
    #: `_fight` pass no allowance at all stayed green against a driver
    #: that could only see the outcome. #958.
    traps: int = 0
    #: Who died in this scene, by name. They still count when XP is shared.
    buried: list[str] = field(default_factory=list)
    #: The traps the page named that were really on the board, by ref. #2002.
    armed: list[str] = field(default_factory=list)
    #: Creatures fielded **on the party's side**, by ref. Not in
    #: `enemies`, and not characters -- they carry no sheet and take no
    #: wear out of the fight. #961.
    allies: list[str] = field(default_factory=list)
    #: Allies who died in it, by the module's name for them. #2069.
    lost_allies: list[str] = field(default_factory=list)
    #: Of those who had to be called, the ones nobody did.
    uncalled: list[str] = field(default_factory=list)
    #: Creatures that walked on after the fight started, in arrival order.
    #: **Not in `enemies`**, which is the opening board -- `cleared`
    #: bookkeeping and the "Against:" line are both written against that,
    #: and a reinforcement is neither. #962.
    arrived: list[str] = field(default_factory=list)
    #: The subset of `arrived` that earns XP, by the module's own rule.
    arrived_worth: list[str] = field(default_factory=list)
    #: Those who ran from an earlier fight and were met again here. Not in
    #: `enemies`: they were paid for when they ran. #2098.
    joined: list[str] = field(default_factory=list)
    #: Foes the party kept from ever coming, and is paid for. #2018.
    prevented: list[str] = field(default_factory=list)
    #: Foes that ran or gave up, by ref. #1873.
    quit: list[str] = field(default_factory=list)
    #: **The in-combat challenge that ran during this fight**, if any, as
    #: `(successes, failures, won)` -- or `None` for every fight that is
    #: not one, which is every fight in every converted module. #922.
    #:
    #: Recorded for the reason `stood`, `surprised`, `traps` and `room`
    #: are: the board does not outlive the fight, so a driver can only see
    #: the outcome, and this component has four worked cases of a plant
    #: staying green against an assertion that could only read that.
    challenge: tuple[int, int, bool] | None = None
    #: Which actions the challenge's checks actually cost, `word -> how
    #: many`. The printed rule is that each check costs a named action on
    #: the turn it is made, and **this is the only evidence it did** --
    #: spending a standard is invisible in the outcome of a fight the
    #: party wins anyway. #922.
    challenge_spent: dict[str, int] = field(default_factory=dict)
    #: The rounds a **standard**-action check was made in, in order. The
    #: printed bound is one per round -- *"while some of the PCs deal with
    #: the attacking monsters, others work to disable the trap"* -- and a
    #: count against the round total cannot see it break: removing the
    #: bound makes nobody attack, so the fight runs to the cap and the
    #: count stays under it. A round appearing twice here is the claim
    #: itself. #922.
    challenge_standards: list[int] = field(default_factory=list)
    #: The direction note handed to the DM, **one per beat that went
    #: somewhere** -- a beat of only assists or refusals moved neither axis
    #: and reports nothing, so it is not recorded.
    #: `#1847`.
    #:
    #: Recorded for the reason `obstacle_rolls` and `challenge_standards`
    #: are: `standing_now` lives on `Playing`, `react` consumes it inside
    #: the beat, and only the last beat's survives the scene -- so removing
    #: the slice `_challenge_beats` passes left every assertion in
    #: `challenge_standing` green while silently reinstating `#1809`'s
    #: clobber. A challenge ends on the beat that settles the tally and
    #: that beat has usually gone one way, so "the last beat" is the one
    #: beat least likely to be the mixed one worth asserting.
    challenge_notes: list[str] = field(default_factory=list)
    #: Every check of a standalone challenge, with who helped. #1931.
    challenge_tries: list[challenge_mod.Attempt] = field(default_factory=list)
    #: How many obstacle checks were **refused for want of the action**.
    #: Expected to be **zero**, and asserted as zero. `#1841`.
    #:
    #: **Zero by ordering rather than by accident.** `_obstacle_try` runs
    #: before `take_turn`, so a creature that can act still has its whole
    #: budget. One that cannot act at all, dying or stunned, is passed over
    #: and not counted: it is not short of an action. #1856. The cost is
    #: still real: it comes out of the budget *before* the turn, so
    #: `take_turn` has less to spend and the character does less.
    #:
    #: So this is a **drift detector**, not a payment check. If the try is
    #: ever moved after the turn, or a second mechanism starts spending
    #: first, this goes non-zero and says so -- which is the only thing
    #: about `Encounter.spend` that is observable from here at all.
    obstacle_unaffordable: int = 0
    #: How many turns were refused a **located** obstacle for standing too
    #: far from it. `#1842`. Counted beside `obstacle_unaffordable` and for
    #: the same reason: the board does not outlive the fight, so a refusal
    #: that is only printed is a refusal no driver can assert on. Stays 0
    #: for every obstacle that names no position, which is all of them
    #: until a module writes one.
    obstacle_unreachable: int = 0
    #: `(round, eid)` for every **standard** action spent on a check --
    #: an in-combat challenge's or an obstacle's. `#1841`.
    #:
    #: **This is the action budget, made observable.** `Encounter.spend`
    #: takes the cost and the board does not outlive the fight, so nothing
    #: could see whether the cost was paid: removing the `spend` call
    #: entirely left every assertion in `obstacle_checks` green. A creature
    #: has one standard action, so the same `(round, eid)` appearing twice
    #: means one was spent that the engine never charged for.
    standard_spenders: list[tuple[int, int]] = field(default_factory=list)
    #: Terrain powers actually laid on this board, by ref. `#1107`.
    #:
    #: Recorded for the reason `stood`, `surprised`, `traps`, `room` and
    #: `challenge` are: the board does not outlive the fight, so a driver
    #: that can only read the outcome cannot tell a placer that ran from
    #: one that did not. Four green plants in this component have been
    #: exactly that.
    features: list[str] = field(default_factory=list)
    #: The dangers that found room on the floor, by name. #2052.
    dangers: list[str] = field(default_factory=list)
    #: Every roll to notice something before a fight, hit or miss:
    #: `(slot, skill, dc, total)`. #1928.
    noticing: list[tuple[int, str, int, int]] = field(default_factory=list)
    #: Every obstacle check made in this fight: `(what, skill, success)`.
    #: `#1837`, and recorded for the same reason `features` just above is
    #: -- a roll made on somebody's turn leaves nothing behind once the
    #: board is gone.
    obstacle_rolls: list[tuple[int, str, str, bool]] = field(
        default_factory=list)
    #: The obstacles that were *opened*, by their printed `what`. Separate
    #: from the rolls because one that needs two consecutive successes can
    #: be rolled four times and opened once -- and because a check that
    #: could not be afforded makes no roll at all, so counting rolls
    #: cannot answer "did the party get through it".
    obstacles_open: list[str] = field(default_factory=list)
    #: What was turned on whoever was there: the round, its name, and how many
    #: it came down on. #2165.
    thrown: list[tuple[int, str, int]] = field(default_factory=list)
    #: How far the scene's `rite` got, and whether the party put an end to it.
    rite: int = 0
    rite_broken: bool = False
    #: How the fight went, one phrase from `beat.FIGHTS`. Empty for any
    #: scene that is not a fight. #943.
    aftermath: str = ""
    #: Where the blow-by-blow went, for a combat scene. Empty otherwise.
    transcript: str = ""
    #: The beats, for a roleplay scene that had any. Empty otherwise.
    played: beat_mod.Playing | None = None

    #: Where a line goes the moment it happens, as well as into `lines`.
    #:
    #: **A scene is assembled and then printed, which is right for an
    #: instrument and unplayable by a person.** Driving the CLI by hand, the
    #: first thing it does is ask the human what their character says --
    #: before the scene text has been printed, because that text is sitting
    #: in `lines` waiting for the scene to finish. You answer three prompts
    #: blind and then read what you were answering.
    #:
    #: Set this and every line is out the moment it exists. `play.py` sets
    #: it when there is a terminal and nothing else does, so `check.py` and
    #: the drivers keep the batched behaviour they assert on.
    echo: Callable[[Line], None] | None = None
    #: All of them fell here, some still dying: what the foes do with them, one of
    #: `away.FATES`. #2394.
    beaten: str = ""
    #: The party ran from this fight, and how it stood then. #2245.
    leaving: away_mod.Plan | None = None
    #: Told how a challenge stands, before its first check and after each. #1957.
    watch: Callable[[challenge_mod.Running], None] = lambda _run: None

    def say(self, line: str, kind: str = "scene", shown: str = "",
            things: tuple[Thing, ...] = ()) -> None:
        if isinstance(line, Line):
            shown, things = shown or line.shown, things or line.things
        made = Line(line, kind, shown, things)
        self.lines.append(made)
        if self.echo is not None:
            self.echo(made)


#: Who joins when a module wants more than the standard four, in order.
#:
#: `story.PARTY` is defender, leader, striker, controller -- one of each role,
#: which is what a published encounter is built against. Past four, the next
#: ones double up a role rather than reaching for something exotic: a second
#: striker, then a second defender, then a second leader. A module asking for
#: six gets a party that still covers every role twice over, which is the
#: shape its own difficulty assumes.
EXTRAS = ["ranger", "paladin", "warlord", "warlock"]


def party_for(size: int) -> list[str]:
    """The classes a party of that size is built from.

    **`module.party_size` was validated, printed by `--validate`, and then
    read by nothing.** `begin` built `story.PARTY` -- a fixed four -- whatever
    the module said, so an adventure written for five 1st-level characters was
    played by four and its own weak-party guidance never applied. Found by
    converting a real module, where `--validate` printed "5 characters" and
    the run then fielded four.

    Clamped to at least one and at most the classes available, because a
    module is user-supplied data and `party_size: 0` should field somebody
    rather than raise three scenes later.
    """
    want = max(1, min(int(size or len(PARTY)), len(PARTY) + len(EXTRAS)))
    return [*PARTY, *EXTRAS][:want]


def begin(module: Module, *, seed: int = 0, pcs: list[str] | None = None) -> Campaign:
    """A fresh campaign at the module's opening scene."""
    party = Party.of(
        pcs or party_for(module.party_size), level=module.party_level, seed=seed,
        themed=True,
    )
    return Campaign(
        module=module.id, seed=seed, scene=module.start,
        party=party, flags=dict(module.flags),
        began=(party.sheets[0].level, party.sheets[0].xp) if party.sheets
        else (),
    )


def play_on(campaign: Campaign, module: Module) -> Campaign:
    """The same party into the next adventure, once this one is done. #1916.

    > *"This is definitely post-adventure and shouldn't factor into play
    > unless the party completes the adventure and the DM continues the
    > story."*

    So it is asked for, never automatic, and it refuses anything but an
    adventure played to its end. Raises `ValueError` with the reason.

    **The people carry over and the book does not.** What a scene id, a flag
    or a clock means belongs to the adventure that wrote it. Time passes
    between two adventures, so the party arrives rested, which is this
    engine's reading. Parcels start again because they are the level's lot
    for one adventure.
    """
    if campaign.ended != "module":
        raise ValueError({
            "wiped": "the party died, so there is nobody to play on with",
            "late": "time ran out, and the adventure was lost",
            "taken": "their hero was taken prisoner, and nobody got them out",
        }.get(campaign.ended, "this adventure is not finished, or the save "
              "does not say how it ended"))
    if module.id in {campaign.module, *_books(campaign)}:
        raise ValueError(f"this party has already finished {module.id!r}")
    # Before the rest, which erases the number that says somebody died.
    campaign.bury()
    party = campaign.party
    for sheet in party.sheets:
        sheet.withheld.clear()
        sheet.kept_back.clear()
        sheet.gripped = ""
    party.rest(extended=True)
    onward = replace(
        campaign,
        module=module.id, scene=module.start, ended="", party=party,
        past=[*campaign.past,
              Finished(module=campaign.module, visited=campaign.visited)],
        flags=dict(module.flags),
        visited=[], recalled=[], fired=[], cleared={}, won=[], behind={},
        quests={},
        without={}, encounters=0, rests=0, parcels=0, looted=[], denied=False,
        aftermath="",
        # Each names a scene of the book, or counts its scenes.
        camps=[], uneasy="", unquiet={}, due={}, put_off="", called="",
        fork="",
        # The time between two adventures is longer than the dead can wait.
        dead=[], caught=[], left=[],
    )
    _new_day(onward)
    return onward


def _stream(campaign: Campaign, scene: Scene, what: str = "") -> Random:
    """One **place's** own dice. See the module docstring.

    **`where`, not `id`, and that is the half `#1814` did not foresee.**
    Keying `cleared` on the place was necessary and not sufficient: the
    dead come off the roster *by ref*, and two scenes at one place drew
    from separate streams, so the second fielded different creatures and
    the subtraction matched nothing. Measured before this changed -- one
    scene drew two refs, its revisit drew two others, and `cleared` held
    all four.

    **A no-op for every module on disk.** `where` is `place or id` and no
    module names a place, so the key string is byte-identical and every
    recorded draw is unchanged.
    """
    return Random(f"{campaign.seed}:{campaign.module}:{scene.where}:{what}")


def seed_for(campaign: Campaign, scene: Scene, what: str) -> int:
    """A scene's seed for something that wants an int rather than a stream.

    **`hash()` must not appear anywhere near this.** The first version of
    `_fight` seeded its board with `campaign.seed + abs(hash(scene.id)) %
    100000`, and `hash()` on a `str` is salted per process -- so the same
    campaign on the same seed fielded different monsters and played different
    fights in every new interpreter. Measured: three runs of one chapter gave
    5.5, 4.5 and 6.0 rounds a fight, and one of the three wiped the party
    where the others finished comfortably.

    It survived the determinism check because that check ran both campaigns
    **in one process**, where `hash()` is stable for the life of the
    interpreter. The probe could not see the thing it was written to see.

    `Random(str)` is seeded from the string's bytes and is stable across
    processes, which `drivers.py campaign_replays` now asserts by running a
    whole campaign in a *subprocess* twice.
    """
    return _stream(campaign, scene, what).randrange(1 << 30)


def _enemy_eids(world: World) -> list[int]:
    """Spawned enemies in spawn order, which is the order the refs went in.

    Entity ids are handed out in sequence, so sorting by id recovers the order
    `field_encounter` spawned the pool in -- which is what lets a flavour be
    matched to the creature it was built for. Matching by ref instead would
    pick the wrong one whenever a scene fields two of the same creature under
    different flavours.
    """
    return sorted(
        eid for eid, side in world.each(Side)
        if (side.team is Team.ENEMY or world.get(eid, Apart) is not None)
        and world.get(eid, Barrier) is None
    )


def _win(scene: Scene, step: Step) -> None:
    """Hand the party the fight without playing it. God mode.

    **For testing the story half without the combat half in the way.** The
    AI policy is the weak part of the engine right now, and a campaign that
    loses a fight in chapter 1 stops -- so every attempt to read four
    scenes of conversation was costing four fights and often ending early.

    Nothing is fielded, nothing is rolled, nothing is harvested: the board
    is never built. That is the point of it rather than a shortcut -- a fast
    fake fight would still spend powers and surges through `harvest`, and
    the party would arrive at the next conversation quietly weaker, which
    is the exact failure this component is warned about.

    **It is loud.** The note goes in `Step.notes`, which the CLI prints, and
    `play.py` says so in its banner. A silent god mode is the quietly-weaker
    party inverted, and a transcript that does not admit its victories were
    free is worse than no transcript.
    """
    step.outcome = "won"
    step.rounds = 0
    called = sum(f.count for f in scene.foes)
    step.say(f"God mode: {called} foe(s) not fielded. The party wins.",
             "note", "God mode: the fight is skipped, and the party wins.")
    step.notes.append(
        f"{scene.id}: GOD MODE -- the fight was skipped, not played. "
        "No damage, no powers spent, no surges. Nothing here is evidence "
        "about combat."
    )


def _fight(
    campaign: Campaign, module: Module, scene: Scene, step: Step,
    *, record: bool = True, seat: Seat | None = None,
    leave: away_mod.Ask | None = None, does: str = town_mod.IN,
) -> None:
    """Field a combat scene, dress it, play it out, and harvest the wear.

    `does` is how the party goes about it, a word of `town.SAYS`. One that creeps past
    unheard has no fight, and the outcome is `"past"`. Heard, it is fought, and nobody is
    surprised.

    `record` writes a transcript per fight into git-ignored `logs/`, the way
    `api/session.py` already does for a fight played over HTTP. It was not
    here at first and the omission cost real time: a campaign wiped its party
    and there was nothing to read back but the summary line, so the only way
    to see what happened was to play it again -- which, while the seeding was
    broken, did not give the same fight twice.
    """
    scene = replace(scene, obstacles=tuple(
        o for o in scene.obstacles if not o.comes_if or _happened(campaign, o.comes_if)))
    draw = _stream(campaign, scene, "cast")
    rested = rested_since_the_last_fight(campaign, module)
    pitch = tension.pitch(campaign.record, rested=rested)
    # **The party's OWN level, not the module's starting one.** Camille:
    # *"select candidate monsters at build, and how many of each at
    # runtime"* -- and runtime is the party that is standing here.
    # `module.party_level` is where they *began*; once they level,
    # budgeting against it sizes every later fight for the party they
    # used to be. Measured on the 2e module: the party reached level 8
    # across its chapters and its fights were still budgeted for 1, so
    # they fell in 2.8 rounds. `#1836`.
    #
    # The lowest level in the party, because a fight sized for the
    # strongest is a fight the weakest cannot survive -- and `harvest`
    # drops the dead, so the floor is the person most likely to be
    # dropped next.
    living = [s.level for s in campaign.party.sheets] or [module.party_level]
    dressed = resolve(
        replace(scene, allies=still_beside(campaign, scene)),
        party_level=min(living), draw=draw,
        party_size=len(campaign.party.sheets),
        stated_size=module.party_size,
        pitch=pitch,
    )
    friends.same_as_before(campaign, scene, dressed)
    if pitch != 1.0 and not scene.xp:
        for line in (tension.says(campaign.record, fight=True),
                     tension.why(campaign.record, rested=rested)):
            if line:
                step.say(line, "note")
    elif pitch != 1.0 and scene.xp:
        step.say(
            "The party's record would have moved this fight's size, but "
            "the module states its XP outright, so it is left alone.",
            "note",
            "This fight is the size the adventure says it is.",
        )
    step.notes += dressed.notes
    # **The dead stay dead on a revisit.** `Campaign.cleared` holds what this
    # scene's fight killed last time, per ref, and those creatures come off
    # the roster before anything is spawned. Without it a scene the module
    # routes back to fielded its whole cast again and the party walked into a
    # room it had cleared. #970.
    #
    # Subtracted in step across `refs` *and* `flavours`, which run parallel
    # and are zipped together twice below -- dropping a ref without its
    # flavour would reflavour the survivors as whatever died.
    # **Keyed on the LOCATION, not the scene.** `#1814`: a revisit
    # written as a second scene is the same place, and keying on the
    # scene id stood the dead back up. `Scene.where` is `place` when
    # the module names one and the scene id otherwise.
    standing = campaign.cleared.get(scene.where) or {}
    if standing:
        keep_refs, keep_flavours, gone = survivors(
            dressed.refs, dressed.flavours, standing)
        dressed.waves, late = still_to_come(dressed.waves, standing, gone)
        gone += late
        # Whoever joined late and lived is who is standing here now.
        lived = [w for w in dressed.waves if w.worth and w.when is None]
        if not keep_refs and lived:
            first = min(lived, key=lambda w: w.at)
            keep_refs = list(first.refs)
            keep_flavours = [first.flavour] * len(first.refs)
            dressed.waves = [w for w in dressed.waves if w is not first]
        dressed.refs = keep_refs
        dressed.flavours = keep_flavours
        if gone:
            step.say(
                f"Already cleared: {len(gone)} creature(s) killed here "
                "before and not fielded again.",
                "note",
                "The ones the party killed here before are still dead.",
            )
    back, whence = turned_up(campaign, module, scene, min(living))
    own = len(dressed.refs)
    step.joined = list(back.refs)
    late = scene.warned.join if scene.warned and dressed.refs else 0
    if back.refs and late > 1:
        dressed.waves += [
            Wave(at=late, every=0, until=0, refs=(ref,), flavour=flavour,
                 worth=False, name=flavour.name, whence=was,
                 says="Somebody who got away from the party before is here.")
            for ref, flavour, was in zip(
                back.refs, back.flavours, whence, strict=True)]
        step.notes.append(
            f"{scene.id}: {len(back.refs)} who got away before come in round "
            f"{late}, and pay no XP a second time")
    elif back.refs:
        dressed.refs = [*dressed.refs, *back.refs]
        dressed.flavours = [*dressed.flavours, *back.flavours]
        step.say(
            f"{len(back.refs)} who got away before are here too, and pay no "
            "XP a second time.", "note",
            "Somebody who got away from the party before is here.")
    joined = len(dressed.refs)
    walking = away_mod.risen(campaign, scene)
    if walking:
        dressed.refs = [*dressed.refs, *(c.rises for c in walking)]
        dressed.flavours = [*dressed.flavours, *(
            Reflavour(name=c.one.name, add_words=("undead",)) for c in walking)]
        names = [c.one.name for c in walking]
        step.say(f"{len(walking)} of the party's own dead walk here, and pay no XP.",
                 "scene", f"{plain.listed(names)} {'is' if len(names) == 1 else 'are'} "
                 "here, dead, and on their feet.")
    if not dressed.refs:
        step.outcome = "skipped"
        step.say(
            "Nothing left to field here -- the party cleared this scene."
            if standing
            else "Nothing written could be fielded for this scene.",
            "note",
            "There is nobody left to fight here." if standing
            else "There is nobody to fight here.",
        )
        return

    board_seed = seed_for(campaign, scene, "fight")
    # **Where the party is standing, which nobody could choose before.**
    # Empty `formation` resolves to the single column the placement has
    # always used, so a campaign that says nothing is unchanged. #994.
    # **From the room's own corner, not the standard floor's.** The
    # formation is laid out from `PARTY_AT`, which is where the column has
    # always begun -- and on a chamber smaller than 16x12 that walks a
    # character off the map. #974.
    plan = scene.map
    room = Shape(plan.width, plan.height) if plan else (
        Shape(*scene.room) if scene.room else FLOOR)
    everybody = [*dressed.refs, *dressed.allies,
                 *(ref for wave in dressed.waves for ref in wave.refs)]
    largest = biggest(everybody, [f.size for f in (*scene.foes, *scene.allies)])
    if room.kind in WALLED and largest > WAY:
        room = Shape(room.width, room.height)
        step.notes.append(
            f"{scene.id}: somebody here is too big for a way through a wall, "
            "so this room has none")
    pillars = None
    if scene.solid:
        asked = sum(many for _, many in scene.solid)
        pillars = pillars_of(room, asked, board_seed, largest)
        step.pillars = pillars
        step.notes.append(
            f"{scene.id}: {len(pillars)} of the page's {asked} solid things "
            f"stand here ({', '.join(f'{n} {what}' for what, n in scene.solid)}"
            "); the squares are ours, not the page's")
    corner, _ = bands_of(room)
    wanted = plan.party(
        campaign.formation, len(campaign.party.sheets)) if plan else formation_mod.squares(
        len(campaign.party.sheets), corner,
        formation_mod.Formation(
            bands=tuple(campaign.formation), spread=campaign.spread),
    )
    standing = [
        spot for spot in wanted
        if 0 <= spot[0] < room.width and 0 <= spot[1] < room.height
    ]
    # **Whoever does not fit is lined up instead, and it is said.** This
    # found a real bug rather than guarding against a hypothetical one: a
    # spread of 3 puts the fourth of four characters on row 12 of a
    # **12-row** board, so `formation.squares` was handing `_fight` an
    # off-board square and `#994`'s own driver asserted it. The others
    # keep the arrangement the player chose; only the overflow moves.
    if len(standing) < len(wanted):
        taken = set(standing)
        for spot in line_up(corner, len(wanted), room, inward=1):
            if len(standing) >= len(wanted):
                break
            if spot not in taken:
                taken.add(spot)
                standing.append(spot)
        step.say(
            f"{len(wanted) - len(set(wanted) & set(standing))} of the "
            f"party did not fit the marching order in a "
            f"{room.width}x{room.height} room and lined up instead.",
            "note",
            "The room is too small for the party to stand as planned, so "
            "some of them line up instead.",
        )
    fielded = field_encounter(
        board_seed,
        module.party_level,
        enemies=dressed.refs,
        party=campaign.party,
        squares=standing,
        # **What the budget has left for traps.** `dress` arms nought to
        # two from its own draw, after `cast_list` has spent the budget,
        # so a trap walked past the ceiling every creature is held to.
        # #958.
        traps=dressed.traps,
        # **The room the module states, if it states one.** Every board
        # was 16x12 whatever the page described, so a corridor and a
        # great hall were the same floor. #974.
        room=room,
        solid=pillars,
        floor=None if plan is None else floors_mod.lay(
            plan, board_seed, module.party_level, dressed.traps) if plan.made else plan.lay,
    )
    world = fielded.world
    # **Anybody the floor stood up, said out loud.** Empty on an ordinary
    # board: `bury` removes the dead and the rest stabilises the dying, so
    # a sheet recorded below zero only reaches a board when the module put
    # two fights back to back with no rest between (#947). That case is
    # outside Camille's ruling, so it is printed rather than silently
    # corrected -- inventing a rest the module did not write is the quiet
    # kind of fix this component is told not to make. #923.
    for note in fielded.clamped:
        step.say(note, "note")
    # **The module's own allies, on the party's side. #961.**
    #
    # Spawned after the party and before the encounter, which is where the
    # opposition's reflavouring happens too, and placed in the party's band
    # rather than the opposition's -- an ally that walked on among the
    # creatures it came to fight would be surrounded before it acted.
    #
    # `Side(team=Team.PC)` on a monster row is a thing the board already
    # supports, and both `harvest` and `table.characters` filter on a
    # `c:<class>` ref precisely so a PC-side non-character does not count
    # as a sheet (#797). So an ally takes no wear out of the fight and
    # cannot be mistaken for a character -- which is right for a per-scene
    # roster and is the limit of what this does.
    helpers: dict[int, str] = {}
    # Whoever has to be called stays off the board until somebody does. #2017.
    callable_ = {o.calls for o in scene.obstacles if o.calls}
    apart = [*zip(dressed.allies, dressed.ally_flavours,
                  dressed.ally_names or [""] * len(dressed.allies), strict=False)]
    waiting_for = {name: [a for a in apart if a[2] == name]
                   for name in callable_ & {a[2] for a in apart}}
    apart = [a for a in apart if a[2] not in callable_]
    dressed.allies = [a[0] for a in apart]
    dressed.ally_flavours = [a[1] for a in apart]
    dressed.ally_names = [a[2] for a in apart]
    step.allies = field_allies(world, dressed, helpers, plan)
    friends.as_they_were(campaign, scene, world, helpers)
    if len(step.allies) < len(dressed.allies):
        step.say(
            f"Only {len(step.allies)} of {len(dressed.allies)} allies "
            "found room to stand beside the party.",
            "note",
        )
    # Off the board, not from the list handed in -- the same correction
    # `surprised` needed, for the same reason.
    step.stood = [
        spot.square
        for eid in sorted(e for e, s in world.each(Side) if s.team is Team.PC)
        if (spot := world.get(eid, Position)) is not None
    ]

    # **What sort of place the fight is in, which nothing ever said.**
    # `World.terrain` was initialised empty and never written to, so all
    # 70 `c.terrain()` gates in content were false in every fight -- the
    # engine's signature failure, silently false, at the largest scale
    # measured (#539).
    #
    # This is option (1) from that issue: **the caller says.** A module
    # states the ground under every encounter, drawn from the same closed
    # `TERRAIN_WORDS` the gate validates against, so nothing here invents
    # a number or rolls a table -- it applies what the adventure printed.
    # The parked half is `content.terrain.dress`, which arranges blocking
    # squares and rough going and is a separate, balance-affecting call.
    # These are just the words.
    # **Before `encounter.start()`**, like the allies and the watcher: a
    # trait arming at the top of round one may read the floor, and a
    # region laid afterwards is one it never saw. #1107.
    step.features = place_features(world, scene)
    if step.features:
        step.say(
            f"The room holds {len(step.features)} usable feature(s): "
            + ", ".join(step.features) + ".",
            "note",
            f"The room holds {plain.listed([_FEATURE] * len(step.features))}"
            ".",
            tuple(Thing(ref, _FEATURE) for ref in step.features),
        )
    said = ground(world, scene)
    if said:
        step.notes.append(
            f"{scene.id}: fought in {said} -- riders that only apply in "
            "that sort of place are live"
        )

    for eid, flavour in zip(_enemy_eids(world), dressed.flavours, strict=False):
        apply_flavour(world, eid, flavour)
        if flavour.apart:
            world.add(eid, Apart())
    take_sides(world)
    guests: dict[int, tuple[str, str, int]] = {}
    if joined > own:
        guests |= zip(_enemy_eids(world)[own:joined], whence, strict=False)
    risen = dict(zip(_enemy_eids(world)[joined:], walking, strict=False))
    for eid, (_, _, hp) in guests.items():
        still_hurt(world, eid, hp)
    step.notes += [
        f"{scene.id}: {said}" for said in stand(
            world, _enemy_eids(world), dressed.flavours, step.stood,
            # Nobody starts where the bars are.
            [] if room.kind == "gated" else ways_through(room))]
    if plan:
        # A rider with no letter has its place on its mount, and none until then.
        for eid, f in zip(_enemy_eids(world), dressed.flavours, strict=False):
            if f.rides and not plan.spots(f.name):
                world.grid.lift(eid)
        over = plan.stand(world, [(eid, f.name, f.spot) for eid, f in zip(
            _enemy_eids(world), dressed.flavours, strict=False)
            if not f.rides or plan.spots(f.name)])
        step.notes.append(
            f"{scene.id}: fought on "
            + ("a floor we made up" if plan.made else "the page's own map")
            + f", {plan.width}x{plan.height}"
            + (f"; {over} have no square of their own on it" if over else ""))
    # Those of this place who haven't noticed yet come off again. #2297.
    waits = unaware_mod.split(world, [
        (eid, ref, flavour, world.need(eid, Position).square) for eid, ref, flavour in zip(
            _enemy_eids(world)[:own], dressed.refs, dressed.flavours, strict=False)],
        unaware_mod.needed(scene)) if plan and not plan.made and scene.objective is None else {}
    for eid in [_enemy_eids(world)[i] for i in waits]:
        world.despawn(eid)
    dressed.refs = [r for i, r in enumerate(dressed.refs) if i not in waits]
    dressed.flavours = [f for i, f in enumerate(dressed.flavours) if i not in waits]
    unaware = unaware_mod.Unaware(world, dict(enumerate(waits.values(), len(dressed.waves))))
    dressed.waves += unaware_mod.waves(waits)
    if waits:
        step.notes.append(f"{scene.id}: {len(waits)} haven't noticed the party yet")
    pairs, afoot = mount_up(world, [*zip(
        _enemy_eids(world), dressed.flavours, strict=False)])
    step.notes += [f"{scene.id}: {said}" for said in afoot]
    if plan:
        plan.stand(world, [(eid, f.rides, "") for eid, f in zip(
            _enemy_eids(world), dressed.flavours, strict=False)
            if f.rides and eid not in pairs and not plan.spots(f.name)])
    if room.kind in WALLED:
        step.notes.append(
            f"{scene.id}: a wall crosses this room; where it stands is ours, "
            "not the page's")

    sharp = max((passive(world, eid, "perception") for eid in _enemy_eids(world)), default=0)
    if does == town_mod.PAST and creep_up(campaign, module, scene, step, sharp):
        step.enemies, step.outcome = dressed.refs[:own], "past"
        step.say("The party gets past, and nobody has heard a thing.", "scene")
        return
    written = None
    if record:
        from combat_engine.transcript import Transcript

        # Attached before `start()`, for the reason `api/session.py` gives:
        # initiative and the traits armed at the top of round one belong in
        # the file, and a transcript that begins on round two is a transcript
        # of the wrong fight.
        written = Transcript.open(
            f"{campaign.module}-{len(campaign.visited):02d}-{scene.id}",
            {
                "campaign": campaign.module,
                "scene": scene.id,
                # **The board's seed, not the campaign's.** `transcript.py`
                # builds a "re-run" line out of this field, and the campaign
                # seed would make that line name a fight nobody played. The
                # honest re-run for a campaign fight is
                # `play.py --play <module> --seed <campaign_seed>`, because
                # the party walks in already worn -- which no single-fight
                # command can reproduce.
                "seed": board_seed,
                "campaign_seed": campaign.seed,
                "level": module.party_level,
                "pcs": [sheet.cls for sheet in campaign.party.sheets],
                "enemies": list(dressed.refs),
                "flavours": [str(f) for f in dressed.flavours],
            },
        )
        written.attach(world)
        step.transcript = str(written.path)

    if dressed.armed and plan and not plan.made:
        floors_mod.arm_drawn(world, plan, [
            (spec, ref) for spec in scene.traps
            if (ref := find_trap(spec.name)) in dressed.armed], board_seed)
    elif dressed.armed:
        lay_named(world, dressed.armed, board_seed, awake=frozenset(dressed.awake),
                  spares=frozenset(dressed.spares))

    heights_mod.settle(world)
    encounter = Encounter(world)
    policy: Policy = DoctrinePolicy()
    if seat is not None:
        policy = seat.sit(world, encounter, policy)
        for eid, name in (*helpers.items(), *(
                (eid, flavour.name) for eid, flavour in zip(
                    _enemy_eids(world), dressed.flavours, strict=False))):
            if name:
                seat.called(eid, name)
    install(world, encounter, {}, default=policy)
    _in_their_turn(world, encounter, [*zip(
        _enemy_eids(world), dressed.flavours, strict=False)])
    _on_the_riders_count(world, encounter, pairs)
    # Attached before `start()`, which is the same reason the transcript is:
    # the watcher counts the opposition at the first round boundary and a
    # trait armed at the top of round one can already have killed somebody.
    # **The module's own word for each creature, which is what a
    # `defeat_foe` objective is written against.** `Reflavour.name` is exactly
    # that -- "what the module calls it" -- and it runs parallel to `refs`,
    # which is the same pairing the flavour loop above relies on. Without this
    # an author would have to know the draw answered `m258`, and could not.
    #
    # Handed over **before** the fight, because the watcher consults it at
    # every round boundary to decide whether it is done.
    named = {
        ref: flavour.name
        for ref, flavour in zip(dressed.refs, dressed.flavours, strict=False)
        if flavour.name
    }
    # **Fielded before the watcher**, because `Watch.attach` captures the
    # thing's id and anything placed afterwards reads to the verdict as never
    # fielded. Same ordering as the transcript above and the same reason.
    # Returns 0 and does nothing for the five objectives that are about the
    # opposition rather than about a thing. #1099.
    field_thing(world, scene.objective, module.party_level)
    #: What winning this fight's own challenge puts out. #1998.
    quench: list[int] = []
    shut = 0
    calls = {ref: wave.name or wave.flavour.name
             for wave in dressed.waves for ref in wave.refs} | named
    gap = sorted(plan.gate) if plan else ways_through(room)[0] if room.kind == "gated" else []

    def bar(kept: bars_mod.Bars) -> None:
        nonlocal shut
        shut = bars_mod.lay(
            world, kept, gap,
            lambda: step.say(f"Broken: {kept.what}.", "scene", kept.broken),
            danger_mod.ref_name(calls, world))
        step.say(f"Shut: {kept.what}. It holds back the {kept.holds}.", "scene",
                 kept.says)
        if seat is not None:
            seat.called(shut, kept.what)

    def dropped(ev: Moved) -> None:
        """A hero on the wrong stone, and the gate is down before their next step. #2434."""
        side = world.get(ev.actor, Side)
        if (shut or scene.bars is None or plan is None or side is None
                or side.team is not Team.PC
                or not {*world.need(ev.actor, Position).squares} & plates):
            return
        plan.clear(world)
        bar(scene.bars)

    plates = frozenset(plan.of_trap("bars", plates=True)) if plan else frozenset()
    if scene.bars is not None and gap:
        if plates:
            world.bus.on(Moved, dropped, late=True)
        else:
            bar(scene.bars)
    after_quake: list[Callable[[], None]] = []
    if scene.dangers:
        for one in danger_mod.lay(world, scene.dangers, board_seed,
                                  danger_mod.ref_name(calls, world),
                                  plan.at if plan and not plan.made else None,
                                  lambda d: step.say(f"Opens: {d.name}.", "scene", d.told),
                                  after_quake):
            step.dangers.append(world.need(one, Ident).ref.removeprefix("z:")
                                .removesuffix(danger_mod.SHUT))
            quench += [one] * any(d.quenched and d.name == step.dangers[-1]
                                  for d in scene.dangers)
        for danger in scene.dangers:
            stands = step.dangers.count(danger.name)
            where = (f"Danger: {danger.name}, from under: {danger.follows}."
                     if danger.follows else
                     f"Danger: {danger.name}, where the page has it."
                     if plan and not plan.made else
                     f"Danger: {danger.name} x{stands}. Where it is, is ours, "
                     "not the page's.")
            if stands and danger.hidden:
                step.notes.append(f"{scene.id}: {where} The players do not know.")
            elif stands:
                step.say(where, "note", danger.says)
            if stands < danger.count:
                step.notes.append(
                    f"{scene.id}: {danger.name}: room for {stands} of "
                    f"{danger.count}")
    if scene.quake is not None:
        shakes = scene.quake
        quake_mod.lay(world, shakes, board_seed, lambda n: step.say(
            f"The ground shakes, in round {n}.", "scene", shakes.says), after_quake)
    watch = watcher(world, scene.objective, len(campaign.party.sheets),
                    named=named)
    # **How many milestones the party brings in.** A fact about the day, so
    # a board that knows only its own fight cannot derive it -- which is why
    # `c.milestone()` answered 0 in every story fight until now while arcade
    # mode had it. Set before `encounter.start()` arms anything, the same
    # placement and the same reason as `api/day.py`: a trait that reads it
    # at arming has to get the right number. #968.
    world.milestones = campaign.milestones
    if world.milestones:
        # **Said out loud, which is what makes it checkable.** The number is
        # otherwise invisible: it is read by traits at arming, inside a world
        # that does not outlive the fight, so nothing above could tell a
        # board that got it from one that did not. This component's own rule
        # is that an unobservable effect gets an event rather than a harness
        # that diffs state. It is also a thing a player should be told -- an
        # action point and any milestone trait are live this fight.
        step.say(
            f"The party brings in {world.milestones} milestone(s), so a "
            "milestone trait is live this fight.",
            "note",
            "The party has kept going without a long rest, and some of what "
            "they can do works better for it.",
        )
    # **Who did not see the party coming.** The engine has had the surprise
    # round since `Encounter.start(surprised=)` -- `Condition.SURPRISED`
    # grants combat advantage and stops the creature acting -- and nothing
    # in `story/` or `api/` had ever passed it, so every campaign fight
    # began with both sides equally ready and a module could not say
    # otherwise. The adventure's own read-aloud describes a creature dozing
    # by a fire. #945.
    #
    # **A free round is a real swing in a fight the budget sized for a fair
    # start**, so it is printed rather than applied quietly: this is a
    # balance lever as much as a narrative one.
    crept = drawn = False
    if does == town_mod.LURE:
        drawn = draw_out(campaign, scene, step, max(
            (passive(world, eid, "insight") for eid in _enemy_eids(world)), default=0))
    elif does == town_mod.UP or (scene.sneak and does == town_mod.IN):
        crept = creep_up(campaign, module, scene, step, sharp)
    caught = (
        [eid for eid in _enemy_eids(world)]
        if scene.readiness in CAUGHT or step.turned or crept or drawn else []
    )
    # Party slots, read back the way a borrowed board does it. #1947.
    party = table_mod.characters(world)
    ambushed = [party[slot] for slot in step.caught if slot < len(party)]
    encounter.start(surprised=[*caught, *ambushed])
    # **Counted off the board after `start`, not from the list before it.**
    # Recording `len(caught)` was recording what this function *meant* to
    # do: a plant that computed the list and then called `start()` with no
    # argument left the count at 3 and every assertion green. So this asks
    # the creatures, which is the only version that can tell an intention
    # from an effect. #945.
    step.surprised = sum(
        1 for eid in caught
        if (held := world.get(eid, Conditions)) is not None
        and held.has(Condition.SURPRISED)
    )
    if step.surprised and step.turned:
        step.say(
            f"Ambush turned: {step.surprised} creature(s) are surprised and "
            "lose the first round.", "note",
            "The party notices them first, and gets to act before they do.")
    elif step.surprised and drawn:
        step.say(
            f"Drawn out: {step.surprised} creature(s) are surprised and lose the first "
            "round.", "note", "They come to see, and the party is waiting for them.")
    elif step.surprised and crept:
        step.say(
            f"Crept up on: {step.surprised} creature(s) are surprised and "
            "lose the first round.", "note",
            "Nobody hears the party coming, and it gets to act first.")
    elif step.surprised:
        step.say(
            f"The opposition is {scene.readiness}: {step.surprised} "
            "creature(s) are surprised and lose the first round.",
            "note",
            f"The other side is {scene.readiness}, and the party gets to act "
            "first.",
        )
    if scene.ambush:
        # Off the board, for the reason above.
        step.ambushed = [
            slot for slot, eid in enumerate(party)
            if (held := world.get(eid, Conditions)) is not None
            and held.has(Condition.SURPRISED)]
        names = [campaign.persona(slot).name
                 or campaign.party.sheets[slot].cls.title()
                 for slot in step.ambushed]
        if names:
            step.say(
                f"Ambush: {', '.join(names)} surprised for the first round.",
                "note",
                f"It's an ambush! {', '.join(names[:-1])}"
                f"{' and ' if names[1:] else ''}{names[-1]} "
                f"{'is' if len(names) == 1 else 'are'} caught off guard and "
                "can't act yet.")
        elif step.noticing and not (step.turned or scene.ambush.safe):
            step.say("Ambush: noticed in time, nobody is surprised.", "note",
                     "Somebody was lying in wait, and the party saw it in "
                     "time.")
    # **Reinforcements, at the top of each round.** A wave encounter
    # imported as a flat cast with every arrival standing on the board at
    # round 1, which is a different fight: the party faced the whole
    # roster at once with no reason to hurry and no escalation. #962.
    #
    # Driven off `world.round` changing rather than a `RoundEnd`
    # subscription, because round 1's arrivals have to be on the board
    # *before* the first turn and there is no round boundary before it.
    arrived_in = 0
    #: The `(wave, round)` arrivals already made ahead of their round.
    early: set[tuple[int, int]] = set()

    #: The waves a `when` has already brought in, and their own dice.
    called: set[int] = set()
    #: Who has had a turn, and what the page calls each foe here at the start.
    acted: set[int] = set()
    opened = [(eid, flavour.name.lower()) for eid, flavour in zip(
        _enemy_eids(world), dressed.flavours, strict=False)]
    #: The waves that will never come: whoever was to bring them in is gone.
    off: set[int] = set()
    chance = Random(seed_for(campaign, scene, "late arrivals"))

    def coming(i: int) -> bool:
        """Is there still somebody to bring this wave in? #2018.

        Those who bring it are here from the start and nobody replaces them,
        so once this says no it is no for good.
        """
        wave = dressed.waves[i]
        if i not in off and any(
                quitting.up(name) < most for name, most in wave.needs):
            off.add(i)
            # Overcome without being met. Not for one that keeps coming: the
            # page pays for a set number of those.
            if wave.worth and not wave.every:
                step.prevented.extend(wave.refs)
            step.say(f"{len(wave.refs)} will not come: whoever was to bring "
                     "them in is gone.", "note")
        return i not in off

    def to_come() -> list[int]:
        """The waves that may still walk on.

        One due this round is still to come until it is in: the empty turn of one who
        fell ends before it. #2593."""
        return [i for i, w in enumerate(dressed.waves) if i not in off and not w.square
                and (i not in called if w.when is not None
                     else max(w.at, w.until) > min(arrived_in, world.round))]

    def nobody_else() -> None:
        """The way in is shut. Paid as in `coming`."""
        for i in to_come():
            off.add(i)
            if dressed.waves[i].worth and not dressed.waves[i].every:
                step.prevented.extend(dressed.waves[i].refs)

    def call(which: list[int], why: str, behind: int | None = None, says: str = "") -> None:
        """Bring in waves whose moment has come. #2015."""
        called.update(which)
        which = [i for i in which if coming(i)]
        if not which:
            return
        step.say(f"Called in by {why}.", "note")
        walk_on([replace(dressed.waves[i], when=None, at=world.round, every=0, until=0,
                         says=says or dressed.waves[i].says) for i in which],
                world.round, behind)

    def waiting(word: str) -> list[tuple[int, Any]]:
        return [(i, w.when[1]) for i, w in enumerate(dressed.waves)
                if w.when is not None and w.when[0] == word
                and i not in called]

    def seen(_ev: Event) -> None:
        if them := unaware.saw():
            call(them, "the sight of the party", says=unaware_mod.SAW)

    def struck(ev: Hit) -> None:
        if ev.cancelled:
            return
        if due := [i for i, ref in waiting("hit_by") if ref == ev.power]:
            call(due, f"{ev.power} hitting")

    #: The marked squares a hero has come onto. #2435.
    trod: set[Any] = set()

    def stepped(ev: EnterSquare) -> None:
        who = world.get(ev.actor, Ident)
        if who is not None and who.ref.startswith("c:"):
            trod.add(ev.square)

    def reached(_: Event) -> None:
        """Asked once the move is over, so nobody comes in under their feet."""
        if plan is not None and (them := [
                i for i, letter in waiting("reached") if trod & {*plan.at(letter)}]):
            call(them, "somebody reaching their place")

    def turned(ev: TurnEnd) -> None:
        """Those that are a state of the board, asked as each turn ends."""
        acted.add(ev.actor)
        seen(ev)
        if them := unaware.listened():
            call(them, "the noise", says=unaware_mod.HEARD)
        after = waiting("acted")
        for name in dict.fromkeys(name for _, name in after):
            them = [eid for eid, called in opened if called == str(name).lower()]
            if all(eid in acted or not alive(world, eid) for eid in them):
                # Of two on one count, the later: behind the first is before the second. #2829.
                last = min([eid for eid in reversed(encounter.order) if eid in them
                            and alive(world, eid)] or them,
                           key=lambda eid: world.need(eid, Initiative).rolled)
                call([i for i, n in after if n == name],
                     f"the last {name} having acted", behind=last)
        down: dict[str, int] = {}
        for eid in _enemy_eids(world):
            who = world.get(eid, Ident)
            if who is not None and not alive(world, eid):
                down[who.ref] = down.get(who.ref, 0) + 1
        for i, most in waiting("fallen"):
            kin = set(dressed.waves[i].refs)
            if sum(down.get(ref, 0) for ref in kin) >= most:
                call([i], f"{most} of their own falling")
        others = foes_up(world)
        late = len(unaware.foes) + sum(
            len(dressed.waves[i].refs) for i in to_come() if dressed.waves[i].when is None)
        for i, most in waiting("left"):
            if others and others + late <= most:
                call([i], f"only {others} of the others being left")
        # Characters only: a familiar or a summon is on their side too.
        hurt = sum(1 for eid, who in world.each(Ident)
                   if who.ref.startswith("c:") and alive(world, eid)
                   and bloodied(world, eid))
        for i, most in waiting("bloodied_heroes"):
            if hurt >= most:
                call([i], f"{hurt} bloodied heroes")

    def rolled() -> None:
        for i, least in waiting("roll"):
            got = chance.randint(1, 20)
            if got >= least:
                call([i], f"a {got} on the d20, needing {least}")

    def answers(name: str, caller: int) -> bool:
        """The ally somebody called comes on, and goes right after the caller."""
        before = set(helpers)
        them = waiting_for.get(name, [])
        stood = field_allies(world, Dressed(
            allies=[a[0] for a in them], ally_flavours=[a[1] for a in them],
            ally_names=[a[2] for a in them]), helpers, plan)
        friends.as_they_were(campaign, scene, world, {
            eid: name for eid, name in helpers.items() if eid not in before})
        for eid in helpers.keys() - before:
            if seat is not None:
                seat.called(eid, name)
            encounter.join(eid, beside=caller)
        if stood:
            del waiting_for[name]
            step.allies += stood
        return bool(stood)

    # Everybody who could ever walk on, each wave as often as it is due.
    listed = sum(
        len(w.refs) * (1 if w.when is not None else sum(
            w.due(r) for r in range(1, max(w.at, w.until) + 1)))
        for w in dressed.waves)

    def walk_on(waves: list[Wave], round_now: int, behind: int | None = None) -> None:
        owed = sum(len(wave.refs) for wave in waves if wave.due(round_now))
        # **Stopped here, since `MAX_ROUNDS` cannot**: a group that comes back
        # every turn keeps the round from ending. #2015.
        if len(step.arrived) + owed > listed:
            raise RuntimeError(
                f"{scene.id}: {len(step.arrived) + owed} would have walked "
                f"on, and only {listed} are listed")
        came = reinforce(world, encounter, waves, round_now,
                         seat.called if seat is not None else None, plan, behind)
        guests.update((eid, (g.one, g.name, g.hp)) for eid, g in world.each(Guest))
        if came:
            said = [w.says for w in waves if w.says and w.due(round_now)]
            step.say(f"{len(came)} walk on in round {round_now}.", "note",
                     " ".join(dict.fromkeys(said))
                     or "More of them are here.")
        if len(came) < owed:
            step.say(f"Only {len(came)} of {owed} reinforcements found room"
                     " to walk on.", "note")
        for ref, worth in came:
            step.arrived.append(ref)
            if worth:
                step.arrived_worth.append(ref)

    def no_pause(_ev: TurnEnd) -> None:
        """The board is clear and more are coming, so they come now. #1994.

        The fight used to end here, and the leader a page sends in third was
        never met. Asked as a turn ends because `Encounter.advance` closes a
        fight for good straight after. A wave that earns nothing does not
        hold a fight open.
        """
        if encounter.winner is not Team.PC:
            return
        # One that waits on the dice was always coming. The other words need
        # somebody alive to bring it about, so theirs never will.
        sure = [i for i, _ in waiting("roll")
                if dressed.waves[i].worth]
        left = [(r, i) for i, wave in enumerate(dressed.waves) if wave.worth
                for r in range(world.round + 1,
                               max(wave.at, wave.until) + 1)
                if wave.due(r) and (i, r) not in early and coming(i)]
        if not left:
            if sure:
                call(sure, "the board being clear")
            elif them := unaware.everybody():
                call(them, "the quiet after the fight", says=unaware_mod.OVER)
            return
        soonest = min(left)[0]
        now = [i for r, i in left if r == soonest]
        early.update((i, soonest) for i in now)
        step.say(f"The board is clear, so the wave due in round {soonest} "
                 "arrives now.", "note",
                 "There is no time to catch a breath.")
        walk_on([dressed.waves[i] for i in now], soonest)

    # Before the arrivals' own watchers, which ask whether the board is clear.
    quitting = Quitting(
        world, lambda line, shown: step.say(line, "note", shown),
        coming=lambda: bool(unaware.foes) or any(
            w.worth and w.when is None and max(w.at, w.until) > world.round
            and coming(i) for i, w in enumerate(dressed.waves)))
    # Before all that asks as a turn ends whether anybody is left to fight.
    world.bus.on(TurnEnd, lambda _ev: take_sides(world), late=True)
    quitting.attach()
    working = Working(scene.rite, lambda line, shown: step.say(
        line, "scene", shown) if shown else step.notes.append(line)
        ) if scene.rite else None
    if working is not None:
        step.say(working.rite.says, "scene")
    if dressed.waves:
        # `turned` first: the last of them falling may be what brings more.
        world.bus.on(TurnEnd, turned, late=True)
        world.bus.on(TurnEnd, no_pause, late=True)
        world.bus.on(Hit, struck, late=True)
        if waiting("reached"):
            world.bus.on(EnterSquare, stepped)
            world.bus.on(MoveEnd, reached, late=True)
            world.bus.on(TurnEnd, reached, late=True)
        if waits:
            world.bus.on(MoveEnd, seen, late=True)
            world.bus.on(DoorMoved, seen, late=True)
            world.bus.on(AttackRolled, lambda ev: unaware.heard(ev.attacker, ev.target))
        for wave in dressed.waves:
            if wave.when is not None and wave.when[0] == "hit_by":
                owner = str(wave.when[1]).rsplit("a", 1)[0]
                if not any(owner in refs for refs in (
                        dressed.refs, *(w.refs for w in dressed.waves))):
                    step.notes.append(
                        f"{scene.id}: nobody here has {wave.when[1]}, so the "
                        f"{len(wave.refs)} it would bring cannot come")
    # **The in-combat challenge, on the fight's own board.** DMG2:
    # *"When a skill challenge occurs in a combat setting, it effectively
    # replaces one or more monsters in the encounter."* -- so it is not a
    # second scene run before or after, it is checks made on turns during
    # this one. `table.borrow` is what makes that possible and it is the
    # facility that had no production caller until now (#911): it wraps a
    # world and an encounter somebody else built, so the challenge rolls
    # against the real party on the real floor.
    #
    # **Which answers the one design question `#922` had left.** Its
    # comment asked whether `table.lay`'s geometry-free board could carry
    # the adjacency two of the sample's skills print. It does not have to:
    # a combined scene borrows the *fight's* board, which has a real
    # `Grid`, so adjacency is an ordinary question there and `lay` is not
    # involved at all.
    fighting = None
    floor = None
    #: round -> how many standard-action checks have been made in it, and
    #: the sentences already said. Both live here rather than on `Running`
    #: because they are facts about *this fight*, and a `Running` is the
    #: challenge's own state in either category of challenge.
    standards: dict[int, int] = {}
    challenge_said: set[str] = set()
    #: Per-obstacle state: how many successes in a row, and which have
    #: given. On the fight rather than on `Running` because an obstacle
    #: is not part of a challenge -- a fight can hold either, both or
    #: neither. `#1837`.
    obstacle_run: dict[int, int] = {}
    obstacle_open: set[int] = set()
    #: How many of a skill's `throws` are used up.
    loose: dict[str, int] = {}
    if scene.in_combat_challenge or scene.obstacles or scene.sway or scene.aid \
            or any(s.gripped for s in campaign.party.sheets):
        # **One table for both mechanisms.** `borrow` maps the party's
        # sheets onto board eids and both need that mapping; borrowing
        # twice would be two tables disagreeing about one board.
        floor = table_mod.borrow(world, encounter, campaign.party)
    swaying = Swaying(
        scene.sway, floor, lambda line, shown: step.say(line, "scene", shown),
        who=lambda i: _who(campaign, i), seat=seat) if scene.sway and floor else None
    aiding = Aiding(
        scene.aid, floor.eids, lambda line, shown: step.say(line, "scene", shown),
        name=lambda eid: _who(campaign, floor.eids.index(eid)),
        seat=seat) if scene.aid and floor else None
    gripped = grip_mod.watch(
        world, campaign.party, floor.eids, lambda line, shown: step.say(line, "scene", shown),
        name=lambda eid: _who(campaign, floor.eids.index(eid))) if floor else None
    if scene.in_combat_challenge:
        fighting = open_challenge(scene, party_level=module.party_level,
                                  **_owed(campaign, scene, step))
        # **Said before the first turn**, because DMG2 is explicit that a
        # challenge the players do not know about cannot shape how they
        # fight: the whole point of the category is choosing between
        # swinging and working the problem.
        step.say(
            f"Also here: a complexity-{scene.complexity} skill challenge, "
            f"{fighting.needs} success(es) before "
            f"{fighting.limit} failures. Primary: "
            f"{', '.join(scene.primary)}.",
            "note",
            "There is more to deal with here than the fight, and the party "
            "needs both. These could help: "
            f"{', '.join(scene.primary)}.",
        )
    while not encounter.finished and world.round <= MAX_ROUNDS:
        if dressed.waves and arrived_in != world.round:
            arrived_in = world.round
            if world.round > 1:
                rolled()
            walk_on([wave for i, wave in enumerate(dressed.waves)
                     if (i, world.round) not in early
                     and wave.due(world.round) and coming(i)], world.round)
        if watch is not None and watch.resolved:
            # **The third exit from the loop.** A fight has always ended when
            # a side was wiped or the round cap ran out; an objective with a
            # duration, or one that is satisfied with the opposition still
            # standing, has to end the moment it is decided. Checked at the
            # top rather than in the `while` condition so that a watcher
            # resolving mid-round still finishes the round it is in -- the
            # watcher only ever updates on `RoundEnd`, so this is the first
            # moment after it.
            break
        actor = world.turn
        if actor is None:
            break
        if leave is not None:
            stuck = away_mod.why_not(world, scene, party)
            if (how := leave(stuck)) and not stuck:
                step.leaving = away_mod.plan(world, scene, party,
                                             campaign.party.sheets, how)
                step.say("The party leaves the fight.", "scene",
                         "You turn and run, back the way you came.")
                break
        if fighting is not None and floor is not None and not fighting.over:
            _in_combat_try(encounter, fighting, floor, actor, step,
                           standards, challenge_said, campaign, seat, loose)
            if fighting.won:
                for one in quench:
                    if (held := world.get(one, Ident)) is None:
                        continue  # it struck its once, and is gone
                    gone = held.ref.removeprefix("z:")
                    world.zones.end(one, "the challenge was won")
                    step.say(f"Out: {gone}.", "note", f"That puts out {gone}.")
        if scene.obstacles and floor is not None:
            # **After the challenge, deliberately.** When a fight holds
            # both, the challenge is what the scene is *about* and the
            # shared standard-action bound should go to it first.
            _obstacle_try(encounter, scene, floor, actor, step,
                          standards, obstacle_run, obstacle_open,
                          still=bool(to_come()), nobody_else=nobody_else,
                          all_stop=quitting.all_stop,
                          seat=seat, working=working, shut=shut,
                          uncalled=waiting_for, answers=answers)
        if swaying is not None:
            swaying.go(world, actor)
        if aiding is not None:
            aiding.go(world, actor)
        if gripped is not None:
            gripped.go(world, actor)
        side = world.get(actor, Side)   # a trap has a turn and no side
        if quitting.listens and side is not None and side.team is Team.PC:
            quitting.talk(encounter, actor, seat)
        if not quitting.go(actor):
            part = world.get(actor, Part)
            if working is not None and part is not None:
                working.go(world, encounter, actor, part.name)
            take_turn(world, encounter, actor, policy)
        encounter.advance()

    if written is not None:
        written.flush()
    # **The standing try to save the dying, before the board's
    # authority ends.** On the live world, so the Heal check reads a
    # real modifier; before `harvest`, which is what carries the
    # result onto the sheets; and before `bury`, so a character who
    # could have been saved is not removed first. #1075.
    # Not with somebody left on the floor: the others are running. #2245.
    if step.leaving is None or not step.leaving.behind:
        rally(world, step)
    if encounter.beaten and step.leaving is None:
        step.beaten = (scene.leaving.taken if scene.leaving else "") or away_mod.kind_of_end(
            world, away_mod.foes(world))
    # **End the encounter, because three of the four ways out of the loop
    # above do not.** `Encounter.finish` is the only caller of
    # `effects.end_encounter`, and `encounter.advance()` is the only path to
    # it -- so the `while` condition reaches it and the three `break`s do
    # not. On a `break` the encounter is *necessarily* unfinished: a
    # finished one would have left through the condition instead.
    #
    # ```
    # while not encounter.finished ...   a side wiped      -> finish() ran
    # world.round > MAX_ROUNDS           the cap           -> did not
    # watch.resolved                     objective decided -> did not
    # actor is None                                        -> did not
    # ```
    #
    # Everything hanging off a `When.ENCOUNTER` effect's `on_end` was
    # skipped on those exits. `c.expose` is the worked case: its whole
    # design rides this moment -- the saving throw that decides whether an
    # exposure becomes a contracted disease is an `on_end` -- so on a
    # completed objective or a capped fight nothing was ever contracted.
    #
    # **After `rally`**, which the comment above requires to run while the
    # board still has its authority, and **before `harvest`**, which is
    # what carries the result onto the sheets: a disease settled here has
    # to be on the creature before the sheets are read.
    #
    # Idempotent -- `finish` returns early when already finished -- so the
    # one exit that did reach it pays nothing. #1097.
    encounter.finish()
    harvest(world, campaign.party)
    if seat is not None:
        seat.rise()
    # **The party's own dead leave it, here and not at the rest.** Camille's
    # ruling, 2026-10-30: a character past the death floor is out of the
    # campaign, and the party plays on short-handed. It has to happen before
    # any rest -- an extended rest sets `hp = None` and erases the number
    # that says somebody died -- and `harvest` is where that number arrives,
    # so this is the first moment it is true and the last one before
    # anything can hide it. #923.
    #
    # `Campaign.bury` rather than `Party.bury`, because `personas`,
    # `control` and `formation` run parallel to the sheets by index.
    step.buried = campaign.bury()
    for who in step.buried:
        step.say(f"{who} is dead and leaves the party.", "note")
    # **Record what this fight killed, so a revisit does not raise it.**
    # Read off the board rather than from the bus log: the question is which
    # creatures are down *now*, which is a state, and `query.alive` is the
    # engine's own answer to it -- `hp > dying_at`, with the character floor
    # the same reader uses everywhere else.
    #
    # Counted per ref and accumulated, because a scene fielding four of the
    # same creature that lost three must field one next time. #970.
    swayed = set(swaying.turned if swaying is not None else ())
    step.lost_allies = [name for eid, name in helpers.items()
                        if not alive(world, eid) or eid in swayed]
    if scene.allies:
        friends.remember(campaign, world, helpers, swayed)
        campaign.beside[scene.id] = dict(Counter(
            name for eid, name in helpers.items()
            if alive(world, eid) and eid not in swayed)
            # Nobody called, so nothing happened to them.
            + Counter({name: len(them) for name, them in waiting_for.items()}))
        for name in helpers.values():
            campaign.beside[scene.id].setdefault(name, 0)
        step.uncalled = sorted(waiting_for)
    lived = {part.name for eid in quitting.left if alive(world, eid)
             and (part := world.get(eid, Part)) is not None}
    campaign.flags.update({f.spared: 1 for f in scene.foes
                           if f.spared and f.name in lived})
    fallen: dict[str, int] = {}
    for eid in _enemy_eids(world):
        who = world.get(eid, Ident)
        if eid in risen and not alive(world, eid):
            risen[eid].rises = ""
        elif who is not None and eid not in guests and eid not in swayed \
                and eid not in risen and not alive(world, eid):
            fallen[who.ref] = fallen.get(who.ref, 0) + 1
    # Gone is gone: one that ran or gave up is not here on a second visit.
    step.quit = list(quitting.ran)
    if working is not None:
        step.rite, step.rite_broken = working.done, working.broken
    for eid, ref in quitting.left.items():
        if eid not in guests and eid not in swayed and eid not in risen:
            fallen[ref] = fallen.get(ref, 0) + 1
    # Those who only turned up here are not this place's own: one still
    # standing goes back on the list, and is here if the party comes back.
    for eid, (one, name, _) in guests.items():
        if eid not in quitting.left and alive(world, eid):
            campaign.fled[one][name].append(world.need(eid, Health).hp)
    for one, name, hp in (
            Counter(whence) - Counter(guests.values())).elements():
        campaign.fled[one][name].append(hp)
    for name, hps in quitting.fled.items():
        if swayed and scene.sway and name == scene.sway.whom:
            continue  # nobody's foe before today, and gone for good
        campaign.fled.setdefault(scene.id, {}).setdefault(name, []).extend(hps)
    record_fallen(campaign.cleared, scene.where, fallen)
    # **The round the fight stopped in, and for an objective that is not the
    # same number.** `world.round` has already rolled over by the time the
    # loop head sees `watch.resolved`, so a `survive` objective for two rounds
    # reported `rounds=3` beside a verdict line reading "2 of 2" -- two
    # numbers for one fight, which is how a reader loses faith in both. The
    # watcher's own count is the authority when there is one.
    step.rounds = watch.rounds if watch is not None and watch.resolved \
        else world.round
    # What the party is paid for, so not those paid for when they ran.
    step.enemies = dressed.refs[:own]
    step.traps = len(list(world.each(Trap)))
    # Off the board: one that found no free square is not there to be paid for.
    if dressed.armed and plan and not plan.made:
        # One trap may be four crossbows, and it is paid for once.
        step.armed = [*dressed.armed]
    elif dressed.armed:
        step.armed = [world.need(e, Ident).ref for e, _ in world.each(Trap)]
    step.room = (world.grid.width, world.grid.height)
    if step.leaving is not None:
        step.outcome = "left"
        campaign.aftermath = "one they ran from"
        return
    objective_line = ""
    if watch is None:
        # **Bit for bit what this did before objectives existed**, which is
        # the whole of the compatibility story: a module that states no
        # objective never builds a watcher and never reaches the branch
        # below. `drivers.py no_objective` is the control for it.
        won = encounter.winner is Team.PC if encounter.winner is not None else False
        step.outcome = "won" if won else "lost"
    else:
        verdict = watch.verdict(
            winner=encounter.winner, fielded=tuple(dressed.refs))
        step.objective = scene.objective.kind if scene.objective else ""
        step.clean = verdict.clean
        step.outcome = "won" if verdict.met else "lost"
        asked = (scene.objective.says if scene.objective else "") or step.objective
        aim = ((scene.objective.says if scene.objective else "")
               or _AIMS.get(step.objective, plain.words(step.objective)))
        # Held, not said, so it can be printed **after** the cast and the
        # result. Said here it came out above "Against:" -- the verdict on a
        # fight before the fight, which reads backwards.
        objective_line = Line(
            f"Objective -- {asked}: {verdict.why}.", "note",
            f"What the party set out to do -- {aim.rstrip('.')}: "
            + ("done." if verdict.met else "not done."))

    # **A combined scene is won only if BOTH halves are.** DMG1's worked
    # sample of this exact encounter states it as the setup: *"the party
    # must both defeat the monsters and overcome the challenge."*
    #
    # **After the objective branch and not inside either**, which is what
    # lets the two compose: a scene may state an objective *and* run a
    # challenge, and this narrows whichever verdict that produced rather
    # than replacing it. The other order -- deciding the challenge first --
    # would have needed the test written twice.
    #
    # An unfinished challenge counts as lost, which is the printed reading
    # rather than a convenience: the sample's failure case is the trap
    # *completing its cycle*, so a fight that ends with the party still
    # working the problem is one where the problem won.
    #
    # **Unless the scene says what losing it costs**, as a page does whose
    # fires then burn on until the fight is over. That is the whole price. #1998.
    if fighting is not None:
        step.challenge = (fighting.successes, fighting.failures,
                          fighting.won)
        burns_on = any(d.quenched for d in scene.dangers)
        if step.outcome == "won" and not fighting.won and not burns_on:
            step.outcome = "lost"
            step.say(
                "The monsters are down and the challenge is not: "
                f"{fighting.tally}. The scene wanted both.",
                "note",
                "The monsters are down, but the other problem was not "
                "solved, and the party needed both.",
            )
        elif fighting.won and step.outcome != "won":
            step.say(
                f"The challenge was overcome -- {fighting.tally} -- but the "
                "fight was not.",
                "note",
                "The other problem was solved, but the fight was not won.",
            )
        else:
            step.say(fighting.tally, "note", told_end(fighting))
        if step.challenge_spent:
            step.say(
                "The challenge cost "
                + ", ".join(f"{n} {word}"
                            for word, n in sorted(step.challenge_spent.items()))
                + " action(s) the party did not spend fighting.",
                "note",
                "Working on it took time away from the fighting.",
            )

    stood, told, unnamed = [], [], []
    for eid, flavour in zip(_enemy_eids(world), dressed.flavours, strict=False):
        ident = world.get(eid, Ident)
        ref = ident.ref if ident else ""
        stood.append(flavour.name or ref or "?")
        told.append(flavour.name or plain.foe(ref))
        if not flavour.name:
            unnamed.append(Thing(ref, told[-1]))
    step.say(f"Against: {', '.join(stood)}", "note",
             f"Against: {', '.join(told)}", tuple(unnamed))
    if step.arrived:
        step.say(
            f"Reinforcements: {len(step.arrived)} walked on after the fight "
            f"started, {len(step.arrived_worth)} of them worth XP.",
            "note",
            f"{len(step.arrived)} more joined the fight after it started.",
        )
    # **How it went, in one phrase from a closed set.** The fight reported
    # `Won in 4 rounds` and sent the blow-by-blow to a transcript nobody
    # reads during play, so a whole encounter of narration material went
    # nowhere. Derived off two printed states -- bloodied, and down -- and
    # read from the sheets, which `harvest` has already written. #943.
    # The `0 <` keeps somebody face-down out of the bloodied count, which
    # **no plant can redden** and is kept anyway: `aftermath` ranks down
    # above bloodied, so a character counted as both cannot change the
    # phrase today. It is the count being a correct count, and the thing
    # that would silently go wrong if that ranking were ever reordered.
    hurt = sum(
        1 for sheet in campaign.party.sheets
        if sheet.hp is not None and sheet.max_hp
        and 0 < sheet.hp <= sheet.max_hp // 2)
    floored = sum(
        1 for sheet in campaign.party.sheets
        if sheet.hp is not None and sheet.hp <= 0)
    step.aftermath = beat_mod.aftermath(
        step.outcome == "won", hurt, floored)
    step.say(
        f"{step.outcome.title()} in {step.rounds} rounds -- "
        f"{step.aftermath}.",
        "note",
        f"The party {'wins' if step.outcome == 'won' else 'loses'} after "
        f"{plain.some(step.rounds, 'round')}: {step.aftermath}.",
    )
    # **Handed to the next conversation's DM**, which is the only reader it
    # has: a derived phrase nothing reads is the same as no phrase, which
    # is what #934 found `Known.near` doing for the whole of its life.
    # Spent on use, like `campaign.denied`, so it colours the scene after
    # the fight and not every scene after that.
    campaign.aftermath = step.aftermath
    if objective_line:
        step.say(objective_line, "note")


def _carried(campaign: Campaign) -> str:
    """What the party walks into this conversation carrying, and spend it.

    **Spent on read, like `campaign.denied`**, and read at the top of
    every roleplay scene rather than where the beats start -- a scene with
    nothing to play returns early, and holding the phrase past it would
    have the DM opening on a battle two scenes back. A flag nothing clears
    is this component's own recorded failure shape.
    """
    held = campaign.aftermath
    campaign.aftermath = ""
    if not held:
        return ""
    return (
        f"The fight just before this was {held}. Use it for the mood and "
        "for how people carry themselves; it is not something anybody "
        "announces."
    )


def speaker_picker(campaign: Campaign, scene: Scene) -> beat_mod.Picker:
    """How this scene draws whose moment a beat is. **The runner rolls.**

    `beat.py` scores the stake and may not generate a number --
    `drivers.dm_constraints` asserts that the model layer cannot roll
    (#794), and it caught an RNG added there for this very choice. So the
    weights come from `beat.weighed` and the draw happens here, which is
    the layer that already owns every other die.

    The stream is `(seed, scene, beat index)`. Per scene and per beat on
    purpose: adding a conversation cannot move who speaks in the scene
    after it, which is the discipline every other draw here follows, and
    the campaign seed is what makes two playthroughs differ while a replay
    still pins.
    """
    def pick(played: list[beat_mod.Actor], weights: list[int],
             at: int) -> beat_mod.Actor:
        stream = Random(f"{campaign.seed}:{scene.id}:{at}:joins")
        return stream.choices(played, weights=weights, k=1)[0]

    return pick


def _what_they_are(campaign: Campaign) -> dict[str, str]:
    """Every hero by name, and what they are: "a deva invoker"."""
    return {campaign.persona(n).name or s.cls.title():
            _a(f"{race_word(s.race)} {s.cls}".strip().lower())
            for n, s in enumerate(campaign.party.sheets)}


def actors_for(campaign: Campaign) -> list[beat_mod.Actor]:
    """The party as the beat loop sees them: who they are and who plays them.

    Position is the join, which is the same thing `harvest` and `_wear` match
    on and for the same reason -- a `Sheet` carries no id, because an id
    belongs to a world and a sheet outlives one.

    **An unconscious character is not an actor.** `hp` at or below zero is
    somebody face-down on the floor, and the loop happily had them
    declaring intents, speaking, and rolling skill checks -- a rogue at
    0 hp with no surges left talked his way through two scenes. Nothing
    went red for it; it reads as correct, which is this component's
    failure mode exactly (#808).

    `hp is None` means full and untouched -- the sheets carry no number
    until a fight harvests one -- so the test has to be explicit about
    that or the whole party is silent before the first battle.
    """
    out = []
    for slot, sheet in enumerate(campaign.party.sheets):
        if sheet.hp is not None and sheet.hp <= 0:
            continue
        who = campaign.persona(slot)
        out.append(beat_mod.Actor(
            slot=slot, name=who.name or sheet.cls.title(), cls=sheet.cls,
            control=campaign.controls(slot), voice=who.voice,
            # A story begun before every class had its own holds the old line.
            wants=(DEFAULT_WANTS.get(sheet.cls.lower(), who.wants)
                   if who.wants == ANY_WANT else who.wants),
            sheet=sheet_line(sheet, who),
            # Structured as well as prose: `beat.stake_in` intersects these
            # with the skills a scene's open affordances ask for, to decide
            # whose moment a beat is.
            skills=tuple(s for s in sheet.skills if s),
            calls=tuple(w for w in (
                *(p for p in who.name.split()
                  if p[:1].isupper() and p.lower() not in ("the", "of")),
                sheet.cls,
                race_word(sheet.race)) if w),
        ))
    return out


def who_is_asked(campaign: Campaign, scene: Scene, line: str) -> list[list[str]]:
    """The companions a typed line asks to do something: names, a list to a request. #2373.

    More than one in a list is one thing put to any of them. For a page to show before
    the line is sent. Which of them rolls is settled once the skill is known: whoever is
    best at it.
    """
    people = actors_for(campaign)
    got = heard.requests(line, beat_mod.askable(scene, people), crowd=bool(scene.npcs))
    return [[a.name for a in people if a.slot in asked.who] for asked in got]


def race_word(ref: str) -> str:
    """A race ref as its printed word, or `""`.

    **Reads `db.localisation()` directly, never through `api/`.** The
    package imports nothing from `api/` and `.importlinter` holds that;
    `db.py` sits below every component, so this is the legal route.

    Worth naming what it costs: `api.wire.names_enabled` gates printed names
    behind `CE_NAMES` for a hosted deployment, and this bypasses that gate.
    Camille's call, 2026-12-07, asked for race in the prompt knowing that --
    an NPC's printed name out of a module already reaches one, so the
    precedent is established rather than set here. It is the tier-1 question
    in `#467`, which is deferred until the first distribution.

    Empty on a machine with no `localization/`, which is the honest answer
    and the one that keeps a fresh clone playable.
    """
    if not ref:
        return ""
    from combat_engine.db import localisation

    got = localisation().get(ref) or {}
    return str(got.get("name", "")) if isinstance(got, dict) else ""


def _a(word: str) -> str:
    return f"{'an' if word[:1].lower() in 'aeiou' else 'a'} {word}" if word else ""


@functools.cache
def _sorts() -> tuple[str, ...]:
    """Every class and ancestry a hero can have, one word each.

    Not the ones that are plain words too, or creatures anybody may speak of.
    """
    every = {race_word(r).lower().strip("()").split()[-1] for r in chargen.RACES
             if race_word(r)} | {str(c).lower() for c in chargen.CLASSES}
    return tuple(sorted(w.strip("()") for w in every if w.strip("()") not in _PLAIN))


_PLAIN = frozenset((
    "assassin", "bugbear", "bullywug", "drow", "duergar", "gnoll", "goblin", "hobgoblin",
    "human", "kapak", "kobold", "minotaur", "monk", "seeker", "shade", "vampire", "warden"))


def sheet_line(sheet: Sheet, who: Persona) -> str:
    """What a character's sheet says about them, for `_COMPANION`. #1772.

    **Returns `""` or a string beginning with a newline**, so an actor with
    nothing to say leaves the prompt byte-identical to the one that was
    measured. `Actor.sheet` says why that matters.

    Four things go in, and the choice of them is the whole design:

    * **trained skills**, which say what a character is good at and are the
      one thing asked for that is genuinely on the sheet;
    * **race**, as its printed word -- the only sheet field that says who
      somebody is rather than what they can do;
    * **what magic they have in a talk**, or a wizard makes some up (#1787);
    * **temperament**, from `Persona.personality`, because `chargen` models
      none of it and `Sheet.background` is a ref with no prose behind it.

    **Level, feats, scores, hp and surges all stay out.** Not an oversight:
    no arithmetic reaches a prompt, because a number in a prompt is a number
    the model quotes back, and a ruling is handed over as a derived word
    rather than a total. Level is the most quotable number on a sheet.

    Skills are listed in the sheet's own order rather than sorted. The order
    is `chargen`'s and is stable per campaign, and sorting would be a second
    arrangement of the same facts for no reader's benefit.
    """
    bits: list[str] = []
    race = race_word(sheet.race)
    trained = [s for s in sheet.skills if s]
    if race and trained:
        bits.append(f"You are {race}, trained in {_and_list(trained)}.")
    elif race:
        bits.append(f"You are {race}.")
    elif trained:
        bits.append(f"You are trained in {_and_list(trained)}.")
    if magic := small_magic.line(sheet.powers):
        bits.append(magic)
    if who.personality:
        bits.append(who.personality)
    if who.tie:
        bits.append(who.tie)
    return "\n" + " ".join(bits) if bits else ""


def _and_list(words: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`. Prose, because the prompt is prose."""
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " and " + words[-1]


def down(campaign: Campaign) -> list[str]:
    """Who is out of it, by name. Printed so the silence is explained.

    A character who simply stops speaking reads as a bug. Saying they are
    down reads as the game.
    """
    return [campaign.persona(slot).name or sheet.cls.title()
            for slot, sheet in enumerate(campaign.party.sheets)
            if sheet.hp is not None and sheet.hp <= 0]


#: The adventure's own graph, read once per process. Built by
#: `scripts/ingest.py` and absent until somebody runs it, which is the
#: normal case -- a module with no graph plays exactly as it did.
class CampaignOver(Exception):
    """`run.step` was called on a campaign that has already ended.

    **Defensive rather than a reproduced bug, and worth saying so.** It
    raised `SystemExit` until `#1852`, and unlike the three sites that
    issue fixed before it, I could not pose this one from a request:
    `api/story.advance` returns early on `story.over`, and the one way
    that flag can disagree with `Campaign.finished` -- an outcome of
    `"held"`, which forces it False -- implies a scene that is not empty,
    so `finished` is False too.

    It is converted anyway because this is **the function the request
    thread runs**. A `BaseException` out of `run.step` is unrecoverable by
    construction no matter which branch raises it, and the cost of not
    being able to prove reachability is one exception class.

    Not a file error, so neither `ModuleError` nor `SaveError` fits: a
    finished campaign is a **state**, and a caller that meets it wants to
    answer 409 rather than 400.
    """


_CANON: dict[str, object] = {}


def _canon(module: Module, past: tuple[str, ...] = ()) -> object | None:
    """What the pages say, or `None` if this module has not been ingested.

    `past` is the adventures this party finished and played on from. **Theirs
    are read whole, ending included; the one in play never is.** #1916.
    """
    key = "|".join((module.id, *past))
    if key not in _CANON:
        from combat_engine.db import ROOT
        from combat_engine.story import graph as graph_mod

        def book(which: str) -> Path:
            return ROOT / "modules" / which / "graph.json"

        here = book(module.id)
        read = [p for p in past if book(p).exists()]
        got = graph_mod.load(here) if here.exists() or read else None
        if got is not None:
            for which in read:
                graph_mod.join(got, graph_mod.load(book(which), ended=True),
                               which)
            graph_mod.one_name(got)
        _CANON[key] = got
    return _CANON[key]


def _books(campaign: Campaign) -> tuple[str, ...]:
    return tuple(p.module for p in campaign.past)


def _may_say(campaign: Campaign, module: Module) -> Callable[[Any], bool] | None:
    """Which printed facts people may tell this party yet. #1915.

    `None` holds nothing back, which is right only for a graph nobody has
    sorted: with no fact marked as common knowledge, two thirds of the book
    would be out of reach for good. `hearsay.warn` says so at load.
    **A book the party has finished is open**, and its pages are marked with
    its own name, so they are never mistaken for this one's.
    """
    canon = _canon(module, _books(campaign))
    if canon is None or not hearsay.is_sorted(canon):
        return None
    been = reached.so_far(campaign, module)
    return lambda fact: ":" in fact.where or reached.is_open(fact, been)


def unsorted(module: Module) -> str:
    """What to say at load when this book can hold nothing back. #1915."""
    canon = _canon(module)
    return hearsay.warn(canon) if canon is not None else ""


def forget_canon(module_id: str = "") -> None:
    """Drop the cached graph for one module, or for all of them.

    **Because `_canon` memoises the `None` sentinel.** A module with no
    graph yet caches `None` on the first roleplay scene, and nothing ever
    looks at the file again for the life of the process -- so a graph
    written *while a campaign runs*, which is exactly what a streaming
    import does, is invisible. The canon layer reads as "this adventure was
    never ingested" for the whole session, which is indistinguishable from
    working.

    Called by `intake.reload` on every successful swap. A caller with no
    streaming import never needs it and nothing changes for them.
    """
    if module_id:
        for key in [k for k in _CANON if module_id in k.split("|")]:
            del _CANON[key]
    else:
        _CANON.clear()


def _roleplay(campaign: Campaign, module: Module, scene: Scene, step: Step,
              director: beat_mod.Director | None,
              ask_human: beat_mod.AskHuman, *, always: bool = False,
              may_end: Callable[[beat_mod.Playing], bool] | None = None) -> None:
    """Play a roleplay scene out, if the module gave it anything to play.

    **A scene with nothing written to do stays what it was**: its brief,
    printed, and on. That was every scene in every module converted so far,
    so the old behaviour is the default rather than a fallback -- and a
    module only pays for beats where its author wrote something.

    **There are three such things, and this guard knew two.** `lore` is also
    something to play, and a scene carrying only lore returned here before
    `_recall` was ever reached, so its facts never rolled and the player was
    never told them -- silently, because a scene that prints its `sets` and
    moves on is exactly what a scene with nothing to do looks like.
    Isolated by adding one NPC to an otherwise identical scene: 0 recall
    lines against 3. It did not bite only because the one converted module
    puts all 8 of its lore rows on a scene that has NPCs. #918.
    """
    # **Read before the early return, so it is spent either way.** The
    # phrase is about the fight immediately before this scene; held past a
    # scene with nothing to play it would have the DM opening on a battle
    # two scenes back. A scene nobody narrates drops it, which is right --
    # nobody was asked.
    carried = _carried(campaign)
    # **`always` is for a vignette, which has something to play with none of
    # those three.** Two characters wanting incompatible things is the thing
    # to play, and it lives in `Scene.vignette` -- so the guard below, which
    # is right for every other kind, would return before a word was said.
    # #976.
    if not (always or scene.affordances or scene.npcs or scene.lore):
        return
    # Said once, at the top of the scene, so a character who never speaks
    # reads as down rather than as broken.
    if (out := down(campaign)):
        step.say(f"  ({', '.join(out)} cannot speak.)", "note")
    seed = seed_for(campaign, scene, "beats")
    table = table_mod.lay(campaign.party, seed=seed)
    #: What a player has been shown of the exchange now going on: its text and its rolls.
    shown: list[tuple[str, list[beat_mod.Ruling]]] = []

    def answered(made: beat_mod.Beat) -> None:
        tell(made)
        shown.append((made.reaction, list(made.rulings)))

    def tell(made: beat_mod.Beat) -> None:
        # The second time round, only what a friend has added. #2654.
        again = bool(shown)
        before, rolled = shown.pop() if again else ("", [])
        # **The player's own recall, before anything else in the beat and
        # in their own second person.** It is what their character already
        # knew walking in, so it comes first, and it is not handed to the
        # DM -- a fact routed through the model comes back in somebody
        # else's mouth, paraphrased, which is the whole reason the
        # companion half is separate.
        # **Ordered by how many of the party knew it, and headed with a
        # count.** `Lore.after` stopped the tavern ladder firing before the
        # player had spoken; it did not stop it arriving all at once, and
        # measured over 25 seeds the unlocking beat delivers **7.7 of the
        # 8 rows** -- all eight in 17 of 25. Eight unheaded lines is a wall
        # a reader cannot rank. #912.
        #
        # **Nothing is capped.** Each row is rolled against its own DC, so
        # the number arriving is the dice and the party's skills rather
        # than a number to pick, and `scripts/CLAUDE.md` is explicit that a
        # silent cap reads as having covered everything.
        #
        # **Ordered by the page's DC, not by how many of us rolled well.**
        # Both were tried. The party's knower-count is tempting -- over 25
        # seeds 28 facts were known by one character of five and 14 by all
        # five, so it separates -- but it is **this run's dice**, so the
        # same scene reads in a different order every campaign and a
        # fixture cannot pin it. The DC is the **author's** statement of
        # how obscure a thing is, it is stable, and on this adventure it is
        # literally a printed ladder: 8, 12, 12, 12, 12, 15, 15, 19. Walking
        # it upwards is the escalating detail the page intends, and it ends
        # on the one somebody had to be good to dig up.
        #
        # **Sorted on the DC alone, and the tier order is the page's.**
        # Knower-count was the obvious tiebreak and is the same mistake one
        # level down: four of these rows are DC 12, so a dice-dependent
        # tiebreak reorders the tier every campaign -- measured, two seeds
        # sharing seven facts printed them in different orders. `sorted` is
        # stable and `_recall` walks `scene.lore` in order, so a one-key
        # sort leaves each tier in the order the adventure prints it.
        #
        # Knower-count still says what the DC cannot, in the "only" below.
        delivered = [knew for knew in made.recalled if knew.knew and not again]
        if len(delivered) > 1:
            step.say(f"  Between you, {len(delivered)} things are already "
                     f"known -- common talk first:", "recall")
        for knew in sorted(delivered, key=lambda r: r.dc):
            # **Only one knower is said out loud**, because that is the
            # fact a reader should weigh: it took the one character who is
            # good at this, and on a reread it is why they are in the party.
            alone = len(knew.knew) == 1
            if knew.mine and alone:
                step.say(f"    Only you know: {knew.fact}", "recall")
            elif knew.mine:
                step.say(f"    You know: {knew.fact}", "recall")
            # **A companion's recall is printed too, attributed.** It
            # still goes to the DM, which says it in their voice -- but
            # the DM was the only path and it drops roughly a quarter
            # of what it is handed (#809). A fact the dice earned
            # reaching nobody is the one loss a player is never owed,
            # and a restatement is the cheap failure to prefer.
            elif alone:
                step.say(f"    Only {knew.knew[0][1]} knows: {knew.fact}", "recall")
            else:
                step.say(f"    {knew.knew[0][1]} knows: {knew.fact}", "recall")
        # **A companion's intent is not printed.** It goes to the DM, which
        # writes it into the paragraph below -- so what a reader sees is one
        # piece of prose in which those things happened, not four captioned
        # declarations and then a reply to them. The person's own line is
        # printed because they typed it and it is theirs.
        for intent in made.intents:
            if not intent.played and not again:
                step.say(f"  {intent.shown}", "mine")
        if now := made.reaction[len(before):].strip():
            step.say(f"  {now}", "dm")
        # The dice after the prose, not before it: a roll is the result of
        # the moment and reads as one. Before, it pre-announced the outcome
        # of a paragraph nobody had read yet.
        #
        # **And the fact beside the roll, because the DM is not a reliable
        # courier.** Playing it found the single successful roll of a scene
        # earning "nobody here has been in the keep long, and that looks
        # less like coincidence than selection" -- which reached the DM and
        # not the player, who saw a passed Insight check and a paragraph of
        # pleasantries. #809 measured that at 6 facts in 20 across the
        # board; in play it eats the ones the dice paid for, which are the
        # only ones a player is owed.
        #
        # So an earned fact is printed, exactly as the player's own lore
        # recall already is, and for the same reason: a fact routed through
        # a model arrives paraphrased, in somebody else's mouth, or not at
        # all. The DM's paragraph is colour on top. That makes delivery
        # true by construction rather than by prompt, and the worst case
        # becomes a harmless restatement instead of a lost payoff.
        for ruling in made.rulings:
            if ruling.affordance != "none" and not any(ruling is r for r in rolled):
                step.say(str(ruling), "roll", "  " + told_ruling(ruling, next(
                    (a.what for a in scene.affordances if a.id == ruling.affordance), "")))
                # Not again, where what stands above was written by code and has it.
                fact = beat_mod.sentence(ruling.fact) if ruling.fact else ""
                if fact and not ruling.exit and fact not in (made.reaction or ""):
                    step.say(f"    {ruling.fact}", "dm", f"    {fact}")
        # After the reaction, because it is the scene closing rather than
        # anybody answering. The DM is not given it -- #807.
        if made.exit_line:
            step.say(f"  {made.exit_line}", "exit")

    # Said as each beat lands rather than after the scene, so a person
    # playing sees beat 1 before being asked about beat 2. With no echo set
    # this is the same list in the same order, which is what the drivers
    # and `check.py` assert on.
    speaks = director or beat_mod.Director(scripted=True)
    # **Per scene, because the stream is keyed on the scene.** The runner
    # owns the draw; `beat.py` only scores the stake. See `speaker_picker`.
    speaks.pick = speaker_picker(campaign, scene)
    speaks.sorts = _sorts()
    playing = beat_mod.play_scene(
        scene, table, actors_for(campaign),
        speaks,
        ask_human=ask_human, party_level=module.party_level,
        after=tell, answered=answered, asked=set(campaign.recalled),
        may_say=_may_say(campaign, module),
        canon=_canon(module, _books(campaign)), told=campaign.told,
        carried=carried,
        may_end=may_end,
        rests=_hears_rest(campaign, module, scene, step),
        party=_what_they_are(campaign), met=(met := set(campaign.met)),
        # The one draw the beat loop makes -- who the DM turns to -- follows
        # the documented stream shape and so needs the campaign's seed.
    )
    campaign.met = sorted(met)
    _still_to_tell(scene, playing, step, speaks)
    # Back onto the campaign, so a `once` row stays rolled across a revisit
    # and across a save. `Playing` does not survive the scene.
    campaign.recalled = sorted(playing.asked)
    _keep(campaign, scene, playing)
    table.strike()
    step.played = playing
    if playing.leads_to:
        step.next_id = playing.leads_to


def _still_to_tell(scene: Scene, playing: beat_mod.Playing, step: Step,
                   speaks: beat_mod.Director) -> None:
    """Say what the scene's text had somebody tell and the talk never reached. #2353.

    The page has them hear it, and later scenes count on that. Not once it has come to
    blows: nobody explains then. Said by whoever knows it, and a sentence that only tells
    the DM that there is something to tell is not read out. #2640.
    """
    if any(r.affordance == beat_mod.START_FIGHT and (r.won or not r.rolled)
           for b in playing.beats for r in b.rulings):
        return
    said = " ".join(b.reaction for b in playing.beats)
    left = [(who, sight.as_note(x, who)) for who, x in scene.to_tell
            if not beat_mod.has_told(said, sight.as_note(x, who))]
    if lines := [x for who, note in left if (x := speaks.parting(scene, who, note))]:
        step.say("  Before you part: " + " ".join(lines), "dm")


def ground(world: World, scene: Scene) -> str:
    """Tell the world what sort of place this is. Returns what it was told.

    **A named function because the note alone could not prove the write.**
    Inline, the only observable was a `Step` note, and a note built from
    `scene.terrain` reads identically to one built from `world.terrain` --
    so the break that stopped writing to the world and kept the note left
    every assertion green. Pulled out, the driver can read `world.terrain`
    and ask `Cast.terrain` directly, which is the thing content depends on.

    Option (1) of #539: the caller says, and a module is the caller. The
    words come from the same closed `TERRAIN_WORDS` the gate validates
    against, refused at load if they do not, so nothing here invents one.
    """
    # No early return for a scene that names no ground. **It was there and
    # breaking it changed nothing**, which is a dead line rather than an
    # untested one: the union with an empty set is a no-op and joining an
    # empty set gives `""`, so the caller writes no note either way.
    world.terrain |= set(scene.terrain)
    return ", ".join(sorted(world.terrain))


def _keep(campaign: Campaign, scene: Scene,
          playing: beat_mod.Playing) -> None:
    """Take in the last reply's inventions, and say how many there were.

    **Camille's ruling is that invention is wanted and contradiction is
    not**, and nothing could hold the DM to its own word until this was
    written down: a man given a knighthood in one paragraph had no history
    at all by the next scene. `beat.keep_made_up` decides what is kept.
    """
    beat_mod.collect_kept(playing)
    did = {r.affordance for b in playing.beats for r in b.rulings
           if r.won or not r.rolled}
    for a in scene.affordances:
        if a.flag and a.id in did:
            campaign.flags[a.flag] = 1
    if playing.kept:
        campaign.log.append(
            f"{scene.id}: {playing.kept} thing(s) the DM made up are now "
            "on record and cannot be contradicted")
    if playing.unsorted:
        campaign.log.append(
            f"{scene.id}: the model did not answer, so what the DM made up "
            f"about {', '.join(playing.unsorted)} was NOT kept")


#: What a typed answer is compared as. Case, surrounding punctuation and a
#: leading article go, because the engine is checking whether the player
#: solved it rather than whether they typed it the way the author did.
#: Refusing *"The crown"* against *"crown"* would be testing typing.
_ARTICLES = ("the ", "a ", "an ")


def _said(answer: str) -> str:
    """One typed answer, flattened for comparison. #960."""
    low = " ".join(answer.split()).strip().lower().strip(".,!?;:\"'")
    for article in _ARTICLES:
        if low.startswith(article):
            low = low[len(article):]
            break
    return low


#: Somebody who has had enough of a puzzle.
_GIVES_UP = re.compile(r"\b(?:(?:give|gave) up|try (?:them |it )?(?:all|every)|"
                       r"every (?:possible )?(?:way|combination))\b", re.IGNORECASE)


def _steps(typed: str, puzzle: Puzzle) -> list[list[int]]:
    """Where the player names each step of each order, -1 for not at all."""
    low = typed.lower()
    return [[min((m.start() for word in step
                  for m in re.finditer(rf"\b{re.escape(word)}\b", low)), default=-1)
             for step in order] for order in puzzle.orders]


def _puzzle(campaign: Campaign, module: Module, scene: Scene, step: Step,
            ask_human: beat_mod.AskHuman) -> None:
    """Pose a puzzle, take answers, and hand out hints. #960.

    The printed design constraint is the book's own sentence -- a puzzle
    *"tests the capabilities of the players at the table instead of their
    characters"* and *"does not"* roll dice to represent what a character
    can do. So there is one mechanic here and it is the concession to a
    stuck player, which the page calls the **"get a clue" check**:

    > *allow the player to roll Intelligence checks or various skill checks
    > to help solve the puzzle. With a successful check (use the Difficulty
    > Class and Damage by level table, leaning toward the hard DCs), give
    > the player a hint*

    Read off DMG page 81 rather than taken from the issue's quote, and the
    parenthesis is the half that decides a number: **the hard band**, not
    moderate. `dc(level, "hard")` is that, so nothing is invented.

    **The plot never stops, which is Camille's standing ruling** -- *"skill
    challenges should never prevent the plot from progressing"* -- and a
    puzzle is the same shape: a stuck puzzle takes the scene's ordinary
    exit, exactly as a lost challenge does. The outcome is recorded so a
    later scene can read it; it does not reroute anybody.

    **A headless run ends stuck, and that is honest rather than a gap.**
    `check.py` plays with `beat.silent`, which types nothing, so the clue
    checks still roll and the puzzle ends unsolved. That keeps the scene
    deterministic in the suite and keeps the solved path out of it -- which
    is why `drivers.puzzle` passes its own `ask_human` rather than trusting
    a seed to produce a solver.
    """
    from combat_engine.dc import dc

    got = scene.puzzle
    if got is None:
        return
    step.say(got.prompt, "scene")
    # One board for the clue checks, struck at the end like a challenge's.
    # A scratch board rather than a fight: `table.lay` is what `#911` built
    # for exactly this, so a trait that fires on a check still fires.
    seed = _stream(campaign, scene, "puzzle").randrange(1 << 30)
    board = table_mod.lay(campaign.party, seed=seed)
    hard = dc(scene.level or module.party_level, "hard")
    skills = got.skills or _CLUE_SKILLS
    spent = attempt = 0
    # Whoever a person plays is asked, and the hero who is best at it thinks.
    asked = next((i for i, who in enumerate(campaign.control[:len(campaign.party.sheets)])
                  if who == "human"), 0)
    try:
        # A line that is no answer at all costs nothing, but not for ever.
        for _ in range(got.tries * 4):
            if attempt == got.tries:
                break
            typed, *_ = ask_human(
                beat_mod.Actor(asked, "", campaign.party.sheets[asked].cls, "human"),
                got.prompt,
            )
            if typed and _GIVES_UP.search(typed):
                break
            places = _steps(typed, got)
            whole = bool(places) and all(at >= 0 for one in places for at in one)
            if typed and got.orders and not whole and not got.answers:
                step.say(f"  {typed!r} names no whole answer.", "note",
                         f"That isn't a whole answer yet. {got.prompt}")
                continue
            if (whole and all(one == sorted(one) for one in places)) or (
                    typed and _said(typed) in {_said(a) for a in got.answers}):
                step.outcome = "solved"
                step.say("Solved.", "note")
                return
            if typed:
                step.say(f"  {typed!r} is not it.", "note")
            # **The hint is earned, not handed over.** A check per failed
            # answer, by the first skill the module names, and only a
            # success buys a clue -- which is the page's rule rather than
            # a consolation.
            skill = skills[attempt % len(skills)]
            thinks = max(0, board.best(skill))
            rolled = board.check(thinks, skill, hard)
            step.say(
                f"  {skill} vs the hard DC {hard}:"
                f" {rolled.total}", "roll",
                f"  {_who(campaign, thinks)} thinks it over with "
                f"{skill}, and "
                + ("sees something." if rolled.total >= hard
                   else "nothing comes."))
            attempt += 1
            if rolled.total >= hard and spent < len(got.clues):
                step.say(f"  A hint: {got.clues[spent]}", "note")
                spent += 1
        step.outcome = "stuck"
        step.say(
            "Stuck -- the party moves on, which is the ruling that a scene"
            " never stops the plot. The outcome is recorded.",
            "note",
            got.stuck or "The party cannot work it out, and moves on.",
        )
    finally:
        board.strike()


def concluded(vignette: Vignette,
              found: set[str]) -> tuple[str, list[VignetteSide]]:
    """Which of the three printed conclusions this vignette reached. #976.

    > *If the conflict resolves itself naturally, the players either
    > compromise, allowing both sides to achieve their goals, or one side
    > capitulates to the other. [...] If both sides refuse to budge [...]
    > an impasse can be a strong outcome.*

    A **named function and not six lines inside `_vignette`**, for the reason
    `survivors` and `record_fallen` are: logic a probe cannot reach is logic
    nobody can check. Posing a compromise through a played scene means
    arranging for two particular affordances to be won, which with no model
    serving is an artefact of the scripted matcher's ordering rather than of
    the scene -- so the read would be asserted against whichever outcome the
    ordering happened to produce.
    """
    reached = [
        side for side in vignette.sides
        if side.wins and any(won in found for won in side.wins)
    ]
    if vignette.sides and len(reached) == len(vignette.sides):
        return "compromise", reached
    if len(reached) == 1:
        return "capitulation", reached
    return "impasse", reached


def _vignette(campaign: Campaign, module: Module, scene: Scene, step: Step,
              director: beat_mod.Director | None,
              ask_human: beat_mod.AskHuman) -> None:
    """A conflict and two goals, resolved by talking. #976.

    The beat loop does the scene; this says **how it ended**, and the
    printed conclusion names three ways:

    > *If the conflict resolves itself naturally, the players either
    > compromise, allowing both sides to achieve their goals, or one side
    > capitulates to the other. [...] If both sides refuse to budge [...]
    > an impasse can be a strong outcome.*

    Read off `Side.wins` against the affordances the scene actually won, so
    the module says what reaching a goal looks like and nothing is judged.
    Both goals reached is a compromise, one is a capitulation, neither is an
    impasse.

    **Impasse is the default and the engine never forces anybody to give
    in**, which is the page's own fallback rather than a shortcut around the
    hard half: it offers *"decide who gives in"*, with *"the PCs should have
    more influence"* when they face NPCs, and then ends on *"If players seem
    unhappy to relent for their PCs, default to an impasse."* Deciding would
    mean judging which side argued better, which is the one thing this
    component has measured the model to be bad at.

    **And an impasse takes the scene's ordinary exit**, which is Camille's
    standing ruling applied to a fifth kind. The outcome is recorded for a
    later scene to read; it reroutes nobody.
    """
    _roleplay(campaign, module, scene, step, director, ask_human, always=True)
    vig = scene.vignette
    if vig is None:          # refused at load; belt and braces
        return
    playing = step.played
    found = playing.found if playing is not None else set()
    verdict, reached = concluded(vig, found)
    if verdict == "compromise":
        step.outcome = "compromise"
        step.say(
            "Compromise -- both sides got what they came for: "
            + "; ".join(side.goal for side in reached), "note",
            "Both sides get what they came for: "
            + "; ".join(side.goal for side in reached))
    elif verdict == "capitulation":
        step.outcome = "capitulation"
        step.say(
            f"{reached[0].name} carried it -- {reached[0].goal}. The other"
            f" side gave way.", "note",
            f"{reached[0].name} gets what they wanted: {reached[0].goal}. "
            "The other side gives way.")
    else:
        step.outcome = "impasse"
        step.say(
            "Impasse -- neither side budged. That is a strong outcome rather"
            " than a failure: it leaves the question open for a later scene,"
            " and the party moves on.", "note",
            "Neither side gives way. The question stays open, and the party "
            "moves on.")
    if playing is not None and playing.stalled >= beat_mod.DUG_IN:
        # Printed, because a scene that ended early for a reason nobody can
        # see reads as a scene that ran out of beats.
        step.say(
            f"  (They dug in -- both sides restated themselves"
            f" {playing.stalled} beats running, so the scene was concluded"
            f" rather than run to its limit.)", "note",
            "  (They were only repeating themselves, so the talk ends here.)")


#: Which checks the "get a clue" rule rolls when a module names none. The
#: page says *"Intelligence checks or various skill checks"*, and a bare
#: ability check is not something `skills.check` expresses -- so these are
#: the five skills this engine reads an Intelligence score through, which
#: is the nearest honest reading of the sentence. #960.
_CLUE_SKILLS = ("arcana", "dungeoneering", "history", "nature", "religion")


def _narratable(scene: Scene, director: beat_mod.Director | None) -> bool:
    """Can this challenge be played as a conversation? #932.

    Two conditions and both are load-bearing:

    * **a director**, because the loop's whole point is that a declared
      intent is matched to a skill. Without one there is nobody to declare
      and `leading` is the honest fallback;
    * **phrasings**, because `Try.what` is *"the only thing the matcher
      compares a declared intent against"*. Measured on `#932`: a bare
      skill name scores **3 of 12** against a written phrasing's 12 of 12,
      and the failures are the dangerous kind -- an intent with nothing to
      match stretched onto a skill, and the one that plainly was athletics
      refused. So a challenge written as bare strings runs the automatic
      path rather than being narrated badly.

    `module.parse` already refuses a half-phrased challenge, so `tries`
    either covers every skill or is empty.
    """
    return bool(director and not director.scripted and scene.tries)


def _challenge_options(scene: Scene) -> tuple:
    """A challenge's skills, as the things the matcher can be offered. #932.

    `Director.match` is handed `Affordance`s and asks which one an intent
    means. A challenge's attemptables are its **skills**, so each becomes
    one -- `id` is the skill and `what` is the phrasing a player would
    type.

    **`once=False`**, because a challenge's own per-skill cap governs reuse
    (`Scene.cap_for`, `#984`) and a second mechanism counting the same
    thing would make the printed cap wrong.

    **No band, and that is deliberate rather than a default.** The band a
    challenge rolls against is the one `challenge.band_of` works out from
    the standing tally, and it moves as the challenge goes -- so there is
    no single value to put here. Nothing reads it either: `Affordance.band`
    is consulted by `beat.roll_affordance`, which the resolver replaces, so
    writing `"moderate"` in would be a number that looks load-bearing and
    is not. Left at the dataclass default.
    """
    from .module import Affordance

    return tuple(
        Affordance(id=t.skill, what=t.what, skill=t.skill, once=False)
        for t in scene.tries
    ) + ((Affordance(id=challenge_mod.ATTACK, what=scene.attack,
                     leads_to=scene.on_failure),) if scene.attack else ())


def _challenge_beats(campaign: Campaign, module: Module, scene: Scene,
                     step: Step, table: table_mod.Table,
                     director: beat_mod.Director,
                     ask_human: beat_mod.AskHuman,
                     run: challenge_mod.Running, *, carried: str = "") -> Any:
    """Play the challenge as a conversation, scoring through `challenge`.

    The resolver is the whole of it: `one_beat` does declare, match and
    react, and hands the roll to `challenge.resolve` -- the same function
    the automatic path calls. Nothing about bands, caps or the tally is
    reproduced here.
    """
    from combat_engine.engine.skills import CheckResult

    from . import challenge as ch

    step.watch(run)
    people = actors_for(campaign)
    options = _challenge_options(scene)
    mine_slots = {a.slot for a in people if not a.played}
    typed = (ask_human is not beat_mod.silent and not director.scripted
             and any(not a.played for a in people))
    #: How many of `run.attempts` `tell` has already printed. #1146.
    shown = len(run.attempts)
    #: The `Playing` the resolver was handed, so `tell` can read the note
    #: it computed. `tell` is `play_scene`'s `after` and receives only the
    #: `Beat`, whose own `standing` field is a list of NPC standings and a
    #: different thing entirely. `#1847`.
    held: list[Any] = []
    #: Where **this beat's** attempts begin in `run.attempts`. `#1809`.
    #:
    #: `resolve` fires once per intent, so a beat with two characters
    #: acting resolves twice. Reading only the last attempt handed the DM
    #: one direction for an exchange that went both ways. Recomputing the
    #: note over this beat's slice means the last `resolve` before `react`
    #: has seen all of them, which is the only ordering that works --
    #: `react` reads `standing_now` inside the beat, so it cannot be
    #: computed after it.
    beat_from = shown

    def resolve(playing: Any, tbl: Any, intent: Any, chosen: Any,
                party_level: int) -> beat_mod.Ruling:
        if chosen.id == ch.ATTACK:
            # Not once he is talked round. After it, the challenge is over and
            # `resolve` takes no more answers.
            run.attacked = not run.over
            return beat_mod.Ruling(slot=intent.slot, name=intent.name,
                                   affordance=chosen.id, won=run.attacked,
                                   exit=run.attacked)
        # A person decides what their own hero does, so theirs never helps
        # unasked. Neither does anybody already doing something this beat.
        mine = {n for n, a in enumerate(people) if not a.played}
        helping = {i for a in run.attempts[beat_from:] for i, _ in a.helped}
        made = ch.resolve(run, tbl, intent.slot, chosen.skill,
                          mine | helping | playing.trying,
                          allow=not intent.played or intent.slot in playing.asked_to)
        step.watch(run)
        # **The fact comes off the challenge, once.** `scene.means` is the
        # printed sentence for that result, and a fact does not become true
        # again on the second success with the same skill -- the probe that
        # found that printed one brazier toppling into the sand three times.
        fact = ""
        if made.rolled:
            said = scene.means(made.skill, won=made.success) or (
                "" if made.dc else dict(scene.fails).get(made.skill, ""))
            if said and said not in run.said:
                run.said.add(said)
                fact = said
        # **The roll is rebuilt, not synthesised.** `Attempt` flattens the
        # check into `natural`/`total`/`dc`/`success`, and `Ruling.roll`
        # wants the `CheckResult` those came out of -- so the numbers go
        # back into one. Every field maps one-for-one; nothing is invented.
        #
        # It matters because `beat`'s `margin()` reads `roll.total` against
        # `dc` to tell the DM how narrowly the check went (#943), and a
        # `None` here would silently drop that for every challenge roll
        # while the transcript still read correctly.
        # **Where they stand, rebuilt after every check.** The goal of the
        # block this feeds is that a success reads as ground gained and a
        # failure as the cost closing -- so it is recomputed here, after
        # `ch.resolve` has moved the tally, rather than once per scene.
        #
        # `playing` is the same object `react` is about to read, and the
        # order in `one_beat` is declare, match, resolve, react -- so the
        # DM sees the standing as of *this* beat's roll, which is the only
        # reading that makes the direction true.
        #
        # The stake comes off the scene's own declared cost, so the looming
        # half names what is actually at risk. `Scene.cost` is a tuple and
        # the first entry is the one `_cost` announces.
        stake = scene.cost[0].says if scene.cost else ""
        playing.standing_now = ch.standing(run, stake, beat_from)
        if not held:
            held.append(playing)
        # The die at once, and not after the words that tell what came of it. #2652.
        show()
        return beat_mod.Ruling(
            slot=intent.slot, name=intent.name, affordance=chosen.id,
            skill=made.skill, dc=made.dc,
            roll=CheckResult(skill=made.skill, natural=made.natural,
                             bonus=made.total - made.natural,
                             total=made.total, dc=made.dc,
                             success=made.success) if made.natural else None,
            won=made.success, fact=fact, together=made.rolled and bool(made.rolled_by))

    def way(slot: int) -> Any:
        """What this companion tries, for `Playing.way`."""
        led = next((a.skill for a in reversed(run.attempts)
                    if a.slot in mine_slots), "")
        skill = ch.way(run, table, slot, led, {a.slot for a in people if a.played})
        return next((o for o in options if o.id == skill), None)

    def takes(intent: Any, wanted: str) -> tuple[Any, str]:
        """What a player's line comes to, for `Playing.takes`. #2365.

        A skill called by name is that skill, whatever the matcher made of it.
        """
        named = heard.skill_named(intent.doing or intent.speech)
        skill = named or wanted
        if skill in ("none", ch.ATTACK):
            return next((o for o in options if o.id == skill), None), ""
        if ch.listed(run, skill):
            return ((None, SPENT.format(skill=skill.capitalize()))
                    if ch.shut(run, skill) else
                    (next((o for o in options if o.id == skill), None), ""))
        if (intent.slot, skill) in run.unlisted:
            return None, ONCE.format(skill=skill.capitalize())
        return beat_mod.Affordance(id=skill, what=f"get somewhere with {skill}", skill=skill,
                          once=False), ""

    def tells(intent: Any, why: str) -> None:
        step.say(f"  {intent.shown}", "mine")
        step.say(f"  {why}", "note", why)

    def hints(intent: Any) -> bool:
        """Answer "what could I try?", from the scene's own list. #2363."""
        if not heard.asks_hint(f"{intent.speech} {intent.doing}"):
            return False
        step.say(f"  {intent.shown}", "mine")
        for skill, what, good in ch.hints(run, table):
            who = " and ".join(_who(campaign, i) for i in good)
            step.say(f"  {skill}: {who}", "note",
                     f"{beat_mod.sentence(what or 'It could help here')} "
                     f"{who} would be best at that ({skill.capitalize()}).")
        return True

    def tried(intents: list[Any]) -> None:
        """Print what a player does, before any roll of the beat."""
        for intent in intents:
            if not intent.played:
                step.say(f"  {intent.shown}", "mine")

    def show() -> None:
        """Print every try that has not been printed yet."""
        nonlocal shown
        for attempt in run.attempts[shown:]:
            step.say(f"  {attempt}", "roll", f"  {_told(campaign, attempt)}")
        shown = len(run.attempts)
        step.watch(run)

    def tell(made: beat_mod.Beat) -> None:
        """Print the beat the way `_roleplay` prints one.

        **A companion's declaration is not printed, and that is
        `_roleplay`'s own rule rather than a shortcut**: it goes to the DM,
        which writes it into the paragraph, *"so what a reader sees is one
        piece of prose in which those things happened, not four captioned
        declarations and then a reply to them"*. The person's own line is
        printed because they typed it.

        My first version captioned every intent under a `"say"` kind. Two
        faults in one line: it contradicted that rule, and `"say"` is not
        in `KINDS`, so `Line.__new__` **silently relabelled all 18 of them
        `"scene"`** -- which read exactly like the resolver never being
        called. See the commit message; it cost four rounds of diagnosis
        aimed at the wrong half.
        """
        # **The opening situation is NOT printed, and that is what
        # `_roleplay` does.** This printer's docstring says it prints a
        # beat the way `_roleplay` prints one, and it did not: it said
        # `made.situation` on the first beat, which `one_beat` sets to
        # `scene.seen` -- the text `run.step` has already printed
        # paragraph by paragraph at the scene header. Every narrated
        # challenge opened by saying its own brief twice.
        #
        # Deleting it rather than de-duplicating it, because beat 1's
        # situation also carries `playing.carried` -- the phrase about the
        # fight immediately before -- and that is **DM context the
        # roleplay path deliberately keeps out of the transcript**. A
        # de-dupe would have left it printed here and nowhere else.
        if made.reaction:
            step.say(f"  {made.reaction}", "dm")
        # **The roll beside the beat that caused it.** #1146. `resolve` has printed
        # it already, before the words; this is for one it did not see. `_challenge`
        # ends with a loop over `run.attempts`, which is the whole of the
        # automatic path's output and is right there -- but on this path
        # the rolls have already happened inside the beats, so printing
        # them only at the end gave a reader four paragraphs of prose and
        # then five mechanical lines detached from it.
        #
        # Matched to `_roleplay`, which prints its roll with its beat, and
        # to this function's own next clause -- the comment below the fact
        # loop already said the fact goes *"after the prose, like the roll
        # in `_roleplay`"*, which was true of the fact and not of the roll.
        #
        # **`run.attempts`, not the `Ruling`, so there is one formatter.**
        # `Attempt.__str__` is what the automatic path prints and what
        # every transcript on this issue quotes; rebuilding the line from
        # `Ruling.roll` would be a second spelling of the same fact and
        # the two would drift. Sliced from a high-water mark because a beat
        # may add several and `resolve` is what appends them.
        nonlocal beat_from
        show()
        # **And the next beat starts here.** `tell` is `play_scene`'s
        # `after`, which runs once per beat after `one_beat` returns, so
        # this is the one place that knows a beat has ended. `#1809`.
        #
        # The note goes on the Step first, while `beat_from` still points
        # at this beat -- only for a beat that actually rolled, since a
        # beat nobody rolled in leaves `standing_now` at the previous
        # beat's value and recording it again would read as a second
        # identical beat. `#1847`.
        if held and len(run.attempts) > beat_from:
            # **Only a beat with a direction to report.** A beat whose
            # attempts were all assists or refusals moved neither axis, so
            # `standing` returns "" -- correctly -- and recording that
            # would make the list's length stop meaning "beats that went
            # somewhere". Measured: 3 of 6 beats in one run are that.
            said = str(held[0].standing_now)
            if said:
                step.challenge_notes.append(said)
        beat_from = len(run.attempts)
        # The fact after the prose, like the roll in `_roleplay`: what the
        # check *meant* is the result of the moment and reads as one.
        for ruling in made.rulings:
            if ruling.fact:
                step.say(f"    {ruling.fact}", "scene")

    if director is not None:
        director.pick = speaker_picker(campaign, scene)
    # **The return value is read, which it was not.** `play_scene` builds
    # the beats and hands them back; this called it for its side effects
    # only, so `step.played` stayed unset and `record_scene` wrote an empty
    # `beats` list for every challenge ever played -- 11 of them, each
    # carrying the key and nothing in it. `beats.py` therefore scored one
    # scene kind while reading as though it scored two. #1781.
    #
    # **The same four the roleplay path supplies**, which this one passed
    # none of. #1851, and each had its own cost:
    #
    # * `canon` -- the DM invented with nothing under "already true", so
    #   the one scene kind that wrote nothing down was also the one told
    #   nothing. `story/CLAUDE.md`: *supply the constraint, do not request
    #   it*;
    # * `told` -- `_keep` reads it and returns on `None`, so a challenge's
    #   inventions were never recorded. Measured before the fix: 65 kept
    #   facts across every save on disk, all 65 from roleplay scenes;
    # * `carried` -- `beat.FIGHTS`'s phrase, dropped on the 3 transitions
    #   on disk that reach a challenge straight out of a fight;
    # * `asked` -- latent today, since no challenge scene in any module
    #   carries a `lore` row, and passed for symmetry with the write-back
    #   below. Reading it without writing it back would track `once` rows
    #   within the scene and forget them at its end.
    #
    # Still **not** copied: `table.strike()`, which `_challenge` does, and
    # `step.next_id = playing.leads_to`, which cannot fire because
    # `_challenge_options` builds affordances with no `leads_to`.
    playing = beat_mod.play_scene(
        scene, table, people, director,
        ask_human=ask_human, party_level=module.party_level,
        after=tell, options=options,
        resolve=resolve, stop=lambda: run.over or ch.no_way_left(run),
        # **Its tally ends a challenge, and `max_beats` does not.** Six exchanges
        # and out was a loss at 2 of 4 with one failure, and a challenge that needs
        # twelve could not be won. With nobody typing, the exchanges are only for
        # the telling, and the party plays on below. #2365.
        may_end=lambda _playing: not typed,
        asked=set(campaign.recalled),
        may_say=_may_say(campaign, module),
        canon=_canon(module, _books(campaign)),
        told=campaign.told, carried=carried,
        rests=_hears_rest(campaign, module, scene, step),
        party=_what_they_are(campaign), way=way,
        shut=lambda skill: run.over or ch.shut(run, skill),
        takes=takes if typed else None, tells=tells, hints=hints if typed else None, tried=tried,
    )
    step.played = playing
    campaign.recalled = sorted(playing.asked)
    _keep(campaign, scene, playing)
    if not run.over:
        ch.play_out(run, table, after=lambda _run: show())
    return run


#: What a player is told before a try that could give nothing. Nobody has rolled.
SPENT = "{skill} has done all it can here. That cost you nothing: try something else."
ONCE = ("You have had your one try at {skill}, which is not what this calls for. That "
        "cost you nothing: try something else.")

#: Why a check could not count, as the player reads it. `Attempt.counted`
#: holds the engine's own reason, which is what the log keeps. #1767.
REFUSED = {
    "over": "but it is already settled",
    "not a listed skill": "but it is no help here",
    "tried once already": "but one try at that is all there is",
    "secondary already used": "but that has given all the help it can",
    "skill capped": "but that has done all it can here",
}


def _who(campaign: Campaign, slot: int) -> str:
    """What to call one character. A group check has no slot, so no name."""
    if slot < 0:
        return "the party"
    return campaign.persona(slot).name or campaign.party.sheets[slot].cls.title()


#: What a room's usable feature is called when nobody has its name. #1945.
_FEATURE = "something to turn on the other side"

#: What each kind of objective asks, for a module that states no `says`.
_AIMS = {
    "defeat_all": "beat them all",
    "diminish": "thin them out",
    "defeat_foe": "bring down the one that mattered",
    "survive": "hold out",
    "hold": "hold the line",
    "destroy": "break what they came to break",
    "protect": "keep safe what they came to guard",
    "carry": "get hold of what they came for",
    "escort": "get their charge where it was going",
}

#: What each award was for, as the end of a sentence.
_EARNED_BY = {
    "encounter": " for the fight",
    "puzzle": " for solving it",
    "challenge": " for getting through it",
    "drama": " for how they played it",
}


def _hardship(cause: str) -> str:
    """A danger or a lack, as something that wears a person down."""
    return (f"going without {cause}" if cause in DEPRIVATIONS
            else f"the {cause}")


def _price(item: Cost) -> str:
    """What a loss takes from one character."""
    what = "healing surge" if item.what == "surge" else item.what
    return plain.some(item.each, what) + (
        " for the rest of the adventure" if item.lasting else "")


def _lose_powers(campaign: Campaign, item: Cost, made: Step) -> None:
    """Take the powers a loss costs, and say whose and which. #1948."""
    usage = item.what.split()[0].upper()
    for slot, sheet in enumerate(campaign.party.sheets):
        who = _who(campaign, slot)
        for _ in range(item.each):
            ref = sheet.power_to_lose(usage)
            if not ref:
                made.say(f"{sheet.cls} has no {item.what} to lose.", "note",
                         f"{who} has no {item.what} to give up.")
                break
            sheet.spent[ref] = 0
            if item.lasting:
                sheet.kept_back.append(ref)
            made.say(f"{sheet.cls} loses {ref}.", "note",
                     f"{who} loses the use of one {item.what}.",
                     (Thing(ref, f"one {item.what}"),))


def _went(total: int, dc: int, won: bool) -> str:
    """How one roll went, as the end of a sentence."""
    close = beat_mod.margin(total, dc) == "barely"
    if won:
        return "only just manages it" if close else "manages it easily"
    return "only just fails" if close else "gets nowhere"


def told_ruling(ruling: beat_mod.Ruling, what: str = "") -> str:
    """One thing somebody tried in a conversation, in plain words. #1932. `what` is the
    affordance's own words, for one that needs no roll."""
    if ruling.roll is None:
        did = beat_mod.deed(what)
        return f"{ruling.name} chooses to {did}." if did else f"{ruling.name} goes ahead."
    return (f"{ruling.name} tries {ruling.skill} and "
            f"{_went(ruling.roll.total, ruling.dc, ruling.won)}.")


def _told(campaign: Campaign, made: challenge_mod.Attempt) -> str:
    return told_try(made, _who(campaign, made.slot),
                    [_who(campaign, i) for i, ok in made.helped if ok],
                    [_who(campaign, i) for i, ok in made.helped if not ok])


#: What an advantage did with a try, as the player reads it. #2375.
SPENT_ON = {"": "", challenge_mod.TWICE: " That was a hard one, and counts twice.",
            challenge_mod.BACK: " That was a hard one, and makes up for something that went "
                                "wrong."}


def told_try(made: challenge_mod.Attempt, who: str,
             helped: Sequence[str] = (), botched: Sequence[str] = ()) -> str:
    """One challenge check in plain words: who, what, and how close. #1767.

    The margin is `beat.margin`, the word the DM is already given, so the
    player and the DM are told the same thing about the same roll.
    """
    lead = f"{who} tries {made.skill}"
    if not made.rolled:
        return f"{lead}, {REFUSED.get(made.counted, 'but it cannot help')}."
    if made.rolled_by:
        return (f"The party tries {made.skill} together, and "
                + ("enough of them manage it."
                   if made.success else "too few of them manage it.")
                + SPENT_ON[made.spent])
    if not made.natural:
        return f"{lead}, and that can't work here."
    if helped:
        lead += f" with help from {' and '.join(helped)}"
    if botched:
        lead += (f", though {' and '.join(botched)} "
                 f"{'gets' if len(botched) == 1 else 'get'} in the way,")
    if made.counted == "assist":
        return f"{lead.rstrip(',')}, and it helps."
    again = " at the second try" if made.rerolled else ""
    return f"{lead} and {_went(made.total, made.dc, made.success)}{again}.{SPENT_ON[made.spent]}"


def _owed(campaign: Campaign, scene: Scene, step: Step) -> dict[str, int]:
    """What an earlier loss left waiting here, spent and said. #1931, #1947."""
    if scene.ahead:
        step.say(f"Starts {scene.ahead} success(es) ahead, for the way they "
                 "came.", "note",
                 "The way the party came has made this easier from the start.")
    owed = campaign.behind.pop(scene.id, 0)
    if owed:
        step.say(f"Starts {owed} failure(s) down, from an earlier loss.",
                 "note",
                 "What went wrong earlier makes this harder from the start.")
    more = campaign.harder.pop(scene.id, 0)
    if more:
        step.say(f"Needs {more} success(es) more, from an earlier loss.",
                 "note",
                 "What went wrong earlier means this will take more to win.")
    return {"behind": owed, "extra": more}


def told_end(run: challenge_mod.Running) -> str:
    """How a challenge came out, with no count in it. #1767."""
    if run.attacked:
        return "The talk is over. The party attacks."
    if run.won:
        if not run.failures:
            return "The party gets through it without a slip."
        if run.failures == run.limit - 1:
            return "The party gets through it, but only just."
        return "The party gets through it."
    if run.needs - run.successes == 1:
        return "It goes against the party, one step short."
    return "It goes against the party."


def _challenge(campaign: Campaign, module: Module, scene: Scene, step: Step,
               choose: Chooser | None,
               director: beat_mod.Director | None = None,
               ask_human: beat_mod.AskHuman | None = None,
               going: challenge_mod.Running | None = None,
               spend: challenge_mod.Spend | None = None) -> challenge_mod.Running:
    """Run a skill challenge on a board with nobody to fight on it.

    **Through the beat loop when there is a director and the challenge
    carries phrasings**, which is Camille's ask on `#932`: *"skill
    challenges look to be currently automatic. They should be based on the
    actions the player (and NPCs) decide to do."*

    Two paths, one rulebook. Both end in `challenge.resolve`, which is why
    it exists as a function: the band reached, the per-skill cap, a carried
    bonus, a spent reroll, the secondary effects and the tally all live in
    `challenge.py` and neither path may re-implement them. The beat loop
    supplies the *conversation*; the scoring is the same code the automatic
    path runs.

    `leading` stays the fallback: with `--no-dm` and no local model there is
    nobody to declare an intent, so the best hero leads and the rest help.
    """
    seed = _stream(campaign, scene, "challenge").randrange(1 << 30)
    table = table_mod.lay(campaign.party, seed=seed)
    narrated = _narratable(scene, director)
    # **Read before the branch, so it is spent either way** -- `_roleplay`
    # does the same and for the same reason: the phrase is about the fight
    # *immediately* before this scene, and one held past an automatic
    # challenge would have the DM opening on a battle two scenes back. A
    # flag nothing clears is this component's own recorded failure shape.
    # #1851.
    carried = _carried(campaign)
    before = len(going.attempts) if going else 0
    if scene.attack:
        step.say("If the talk goes wrong, it comes to a fight.", "note")
    if scene.gift:
        step.say(_the_price(scene.gift, _purse(campaign)), "note")
    run = going or challenge_mod.open_challenge(
        scene, party_level=module.party_level, record=campaign.record,
        **_owed(campaign, scene, step))
    run.asks = spend
    if narrated:
        run = _challenge_beats(campaign, module, scene, step, table,
                               director, ask_human or beat_mod.silent, run,
                               carried=carried)
        if tension.footing(campaign.record):
            step.say(tension.says(campaign.record), "note")
    else:
        if tension.footing(campaign.record):
            step.say(tension.says(campaign.record), "note")
        shown = before

        # Said as each check happens, so a player who chooses the next one
        # has read the last. `_challenge_beats.tell` does the same. #1957.
        def tell(run: challenge_mod.Running) -> None:
            nonlocal shown
            for made in run.attempts[shown:]:
                step.say(f"  {made}", "roll",
                         f"  {_told(campaign, made)}")
                # **What the roll meant, when the module said**, and only for
                # a roll that counted: a refused skill did not happen, so
                # neither its success nor its failure text is true. #932.
                #
                # **And each sentence once.** The text is a *fact*, and a fact
                # does not become true again on the second success with the
                # same skill: one probe printed the same brazier toppling into
                # the sand three times, which reads as three braziers.
                if made.rolled:
                    meant = scene.means(made.skill, won=made.success)
                    if meant and meant not in run.said:
                        run.said.add(meant)
                        step.say(f"    {meant}", "scene")
            shown = len(run.attempts)
            step.watch(run)

        tell(run)
        run = challenge_mod.play_out(run, table, choose=choose, after=tell)
    table.strike()
    step.say(run.tally, "note",
             told_end(run) if going is None or run.done else long_mod.stands(vars(run)))
    step.challenge_tries = run.attempts[before:]
    step.challenge = (run.successes, run.failures, run.won)
    if going is not None and not run.done:
        step.outcome = "under way"
        return run
    step.outcome = "won" if run.won else "lost"
    if run.won and scene.gift:
        owed_ = scene.gift.price(run.won_with)
        if owed_ > _purse(campaign):
            step.outcome = "lost"
            step.say(f"The price is {owed_:,} gold, and the party does not have it. "
                     "There is no deal.", "note")
        else:
            raising.pay(campaign, owed_)
            step.say(f"The party gives up {owed_:,} gold for it.", "note")
    return run


def _long_begins(campaign: Campaign, module: Module, scene: Scene, step: Step) -> None:
    """Open a challenge that runs on between the scenes it covers. #2374."""
    step.outcome = "under way"
    if scene.id in campaign.long:
        return
    run = challenge_mod.open_challenge(
        scene, party_level=module.party_level, record=campaign.record,
        **_owed(campaign, scene, step))
    campaign.long[scene.id] = long_mod.begin(run)
    step.watch(run)
    step.say(f"Runs through {len(scene.spans)} scenes: {run.tally}", "note",
             "This is not settled here. Things will get in the way as the party goes on, "
             f"and {run.needs} of them have to go well before {run.limit} go badly."
             + (f" The party has {run.advantages} advantages to spend on hard ones."
                if run.advantages else ""))


def _in_the_way(campaign: Campaign, module: Module) -> long_mod.Due | None:
    """What stands before the next scene, unless that has just burst in on the party."""
    if campaign.called or campaign.put_off or campaign.bound:
        return None
    return long_mod.due(campaign, module, module.scene(campaign.scene))


def facing(campaign: Campaign, module: Module) -> Scene:
    """What the next `step` plays: the scene in line, or a thing in the way of it. #2374.

    It stays the same until that step is over.
    """
    due = _in_the_way(campaign, module)
    return long_mod.at(due) if due else module.scene(campaign.scene)


def _hurdle(campaign: Campaign, module: Module, due: long_mod.Due, made: Step,
            choose: Chooser | None, director: beat_mod.Director | None,
            ask_human: beat_mod.AskHuman, owe: bool, picks: bool,
            spend: challenge_mod.Spend | None) -> None:
    """Play one thing in the way. The scene behind it is still the next one. #2374."""
    whole, scene = due.whole, long_mod.at(due)
    made.scene = scene
    was = campaign.long[whole.id]
    for paragraph in scene.seen.split("\n\n"):
        made.say(paragraph.strip(), "scene")
    run = _challenge(campaign, module, scene, made, choose, director, ask_human,
                     long_mod.again(scene, was, party_level=module.party_level,
                                    record=campaign.record), spend)
    was = campaign.long[whole.id] = long_mod.keep(run, was)
    was["used"].append(due.number)
    was["left"][campaign.scene] = due.more
    _long_moves(campaign, module, whole, made, owe, picks)


def _long_moves(campaign: Campaign, module: Module, whole: Scene, step: Step,
                owe: bool, picks: bool) -> None:
    """What the tally brings on now, and what the end of it pays or costs. #2374."""
    was = campaign.long[whole.id]
    for bite in long_mod.bites(whole, was):
        step.say(bite.says, "scene")
        _put_on_record(campaign, whole, bite.about, bite.says)
    if not (over := long_mod.ended(was)):
        return
    was["over"] = over
    # On a step of its own: the scene it ended in may be a fight that went another way.
    made = Step(scene=whole, echo=step.echo, outcome=over)
    made.challenge = (was["successes"], was["failures"], over == "won")
    were_up = falls_mod.standing(campaign)
    quests(campaign, module, whole, made)
    reward(campaign, module, whole, made, owe)
    hoard(campaign, module, whole, made, picks)
    learn(campaign, whole, made)
    search(campaign, whole, made)
    charge(campaign, whole, made)
    falls_mod.tend(campaign, were_up, seed_for(campaign, whole, "falls"), made)
    if over == "won":
        campaign.found += treasure.given(whole)
        for note in loot.hand_over(campaign.party.sheets, whole.grants,
                                   lambda ref, turn: _given(campaign, ref, turn)):
            made.say(note, "note")
    campaign.record.append(over)
    step.lines += made.lines


def _long_news(campaign: Campaign, module: Module, scene: Scene, made: Step,
               ran: dict[str, list[int]], owe: bool, picks: bool) -> None:
    """What this scene did to a challenge that covers it: who got away, what was won."""
    away = {who for who, hps in campaign.fled.get(scene.id, {}).items()
            if len(hps) > len(ran.get(who, []))}
    won = made.played.found if made.played is not None else ()
    for sid, was in campaign.long.items():
        whole = module.scenes.get(sid)
        if whole is None or was["over"]:
            continue
        good, bad = long_mod.news(whole, was, long_mod.within(module, whole, scene), won, away)
        if not (good or bad):
            continue
        over = long_mod.ended(was)
        made.say(f"{sid}: {good} success(es) and {bad} failure(s) from here, now "
                 f"{was['successes']} of {was['needs']} and {was['failures']} of "
                 f"{was['limit']}.", "note",
                 ("Somebody got away, and will talk. " if bad and away else "")
                 + ("That settles it, for the party." if over == "won" else
                    "That settles it, against the party." if over
                    else long_mod.stands(was)))
        _long_moves(campaign, module, whole, made, owe, picks)


def _the_price(gift: Gift, purse: int) -> str:
    """What a player should know before the first try. #2255."""
    least = min([gift.gp, *(gp for _at, gp in gift.less)])
    if purse < least:
        return (f"Agreeing will cost the party at least {least:,} gold, and they have "
                f"{purse:,}. However well they talk, there will be no deal.")
    return (f"Agreeing will cost the party {gift.gp:,} gold"
            + (f", or as little as {least:,} if they use {plain.words(gift.skill)} well"
               if least < gift.gp else "")
            + f". They have {purse:,}. If they can't pay, there is no deal.")


def _purse(campaign: Campaign) -> int:
    return sum(s.coins for s in campaign.party.sheets)


def _in_combat_try(
    encounter: Encounter,
    run: challenge_mod.Running,
    floor: table_mod.Table,
    actor: int,
    step: Step,
    standards: dict[int, int],
    said: set[str],
    campaign: Campaign,
    seat: Seat | None = None,
    loose: dict[str, int] | None = None,
) -> None:
    """One character's challenge check on its own turn, paid in actions. `#922`.

    The printed rule this exists for, DMG2 chapter 3:

    > *"In an in-combat skill challenge, each skill check needs an
    > associated action type -- standard, move, or minor. Using move or
    > minor actions for skill checks can make it easier for the characters
    > to fight and pursue the challenge at the same time."*

    So the cost is real: `Encounter.spend` takes it out of this creature's
    budget, which is the same call a power pays with, and a check it cannot
    afford is **refused rather than rolled free**. That is the whole
    difference between an in-combat challenge and a standalone one running
    beside a fight -- without it the party gets the challenge for nothing
    and the category is just a fight with extra text.

    **At most one standard-action check per round, and the reason is
    printed.** DMG1's worked sample of this exact scene:

    > *"While some of the PCs deal with the attacking monsters, others work
    > to disable or destroy the trap before it can overcome the
    > adventurers."*

    and DMG2's ground rule from the other side:

    > *"The danger of using a skill challenge is that it can tie up a
    > single character for multiple rounds while everyone else is 'having
    > fun' in combat."*

    A standard action **is** the character's turn, so without a bound every
    character spends every turn on the challenge and nobody fights -- which
    is not *"some of the PCs"*, it is all of them. Move and minor checks are
    unbounded because the printed sentence above says they are the ones
    meant to be made alongside fighting.

    **This is the one piece of policy here and it is named as such.** The
    books give the action costs and the warning; they do not give a number,
    so "one standard per round" is this engine's reading of *"some ... and
    others"* and the per-skill cap (`#984`) is what rotates *which*
    character, since DMG2's own example of what not to do is the rogue
    spending the whole fight on Thievery.

    Does nothing at all for a creature that is not one of the party's
    characters -- a monster's turn, an ally's turn, a familiar's -- because
    `floor.eids` is `table.characters()`, which carries the same `c:` ident
    filter `harvest` does.
    """
    eids = list(floor.eids)
    if actor not in eids:
        return
    slot = eids.index(actor)
    # What this creature's budget can still cover. Asked of the encounter
    # rather than worked out here, so a dazed character -- one action of any
    # kind -- and a creature that has already acted are both handled by the
    # rule that already knows about them. `DOWNGRADES` means a standard can
    # pay for a move, which is printed and is why this is three questions
    # rather than a look at one counter.
    affordable = frozenset(
        word for word in IN_COMBAT_ACTIONS
        if encounter.can_spend(actor, ActionType(word))
    )
    if not affordable:
        return
    # **The standard-action bound, before the pick rather than after.**
    # Narrowing what is affordable makes the chooser take the best *move or
    # minor* check it has instead of returning nothing, which is the
    # difference between a character helping cheaply and a character
    # standing idle because somebody else took the standard this round.
    #
    # **Not for a hero somebody plays**: the bound is ours and stands in for
    # choosing, and they choose. #2161.
    held = seat is not None and seat.holds(actor)
    loose = {} if loose is None else loose
    left = {t.skill: t.throws[loose.get(t.skill, 0):]
            for t in run.scene.tries if t.throws}
    if not held and standards.get(encounter.world.round, 0) >= 1:
        affordable = affordable - {"standard"}
        if not affordable:
            return
    skill = (_asked(seat, actor, run, floor, slot, affordable, left, encounter.world)
             if seat is not None and held
             else in_combat_pick(run, floor, slot, affordable,
                                 [s for s, more in left.items() if not more]))
    if not skill:
        return
    cost = run.scene.action_for(skill)
    if cost not in IN_COMBAT_ACTIONS:
        # `parse` requires an action on every skill of an in-combat
        # challenge, so this is unreachable through a validated module --
        # and it is a refusal rather than a default, because defaulting to
        # `standard` here is exactly the silent wrong answer the printed
        # per-check rule exists to prevent.
        return
    if not encounter.spend(actor, ActionType(cost)):
        return
    if cost == "standard":
        standards[encounter.world.round] = standards.get(
            encounter.world.round, 0) + 1
        step.challenge_standards.append(encounter.world.round)
        step.standard_spenders.append((encounter.world.round, actor))
    step.challenge_spent[cost] = step.challenge_spent.get(cost, 0) + 1
    made = challenge_attempt(run, floor, slot, skill)
    step.say(f"  {made}", "roll",
             f"  {_told(campaign, made)}")
    # **What the roll meant, each sentence once**, which is `#932`'s rule
    # and needs state that outlives a turn here -- the standalone challenge
    # builds its `meant_already` set in one pass over `run.attempts`, and
    # these arrive one per turn across the whole fight. A refused roll says
    # nothing, because a refused attempt did not happen.
    if made.rolled:
        meant = run.scene.means(made.skill, won=made.success)
        if meant and meant not in said:
            said.add(meant)
            step.say(f"    {meant}", "scene")
    if made.rolled and made.success and left.get(made.skill):
        # One is used up either way: the page says the hero may let it strike.
        loose[made.skill] = loose.get(made.skill, 0) + 1
        one = left[made.skill][0]
        aim = thrown_mod.best(encounter.world, actor, one)
        if aim is not None and aim.gain > 0:
            _lets_go(encounter.world, one, aim, step)


def _lets_go(world: World, one: thrown_mod.Thrown, aim: thrown_mod.Aim,
             step: Step) -> None:
    """It lands. The blows themselves are the fight's own lines. #2165."""
    step.say(f"  {one.does.name}: let loose on {len(aim.foes)} foe(s) and "
             f"{len(aim.friends)} friend(s)", "note", f"  {one.does.says}")
    struck = thrown_mod.let_go(world, one, aim)
    step.thrown.append((world.round, one.does.name, len(struck)))


def _asked(seat: Seat, actor: int, run: challenge_mod.Running,
           floor: table_mod.Table, slot: int, affordable: frozenset[str],
           left: dict[str, tuple[thrown_mod.Thrown, ...]], world: World) -> str:
    """Which skill the person playing this hero wants to try, or `""`. #2161."""
    open_ = [o for o in challenge_mod.offers(run, floor, slot)
             if o.kind in ("lead", "assist")
             and run.scene.action_for(o.skill) in affordable
             and left.get(o.skill, True)]
    if not open_:
        return ""

    def catches(skill: str) -> tuple[int, ...]:
        aim = thrown_mod.best(world, actor, left[skill][0]) if left.get(skill) else None
        return aim.foes + aim.friends if aim is not None and aim.gain > 0 else ()

    chosen = seat.offer(actor, [
        Way(next((t.what for t in run.scene.tries if t.skill == o.skill), "")
            or o.skill,
            run.scene.action_for(o.skill), o.skill, o.bonus,
            o.dc - (run.pending_bonus if o.kind == "lead" else 0), catches(o.skill))
        for o in open_], Tally(run.successes, run.needs, run.failures, run.limit))
    return "" if chosen is None else open_[chosen].skill


def _happened(campaign: Campaign, what: str) -> bool:
    """A flag that is up, or a scene already played. Empty never happened."""
    return bool(what) and (what in campaign.visited
                           or bool(campaign.flags.get(what, 0)))


def look_round(campaign: Campaign, module: Module, scene: Scene,
               step: Step) -> None:
    """Roll for what the page lets somebody notice before a fight. #1928.

    **One roll a character a skill, however many numbers the page prints**,
    so a result that beats the higher one has beaten the lower one too.

    On a scratch board that is never struck: a look costs nothing, so nothing
    about it may reach the sheets, and its own stream leaves the fight after
    it with the dice it always had. A miss is not printed, because "you
    missed something" is a hint. It is on `Step.noticing`.
    """
    been = {module.scenes[s].where for s in campaign.visited
            if s in module.scenes}
    hidden = scene.ambush
    if hidden and _happened(campaign, hidden.unless):
        step.say(f"Ambush: off, because of {hidden.unless}.", "note",
                 "The party has seen this coming, and nobody is caught off "
                 "guard.")
        hidden = None
    if not (scene.notices or hidden) or scene.where in been:
        return
    table = table_mod.lay(campaign.party,
                          seed=seed_for(campaign, scene, "notice"))
    totals: dict[tuple[int, str], int] = {}
    for notice in scene.notices:
        if not notice.dc:
            if notice.says:
                step.say(notice.says, "scene")
            _in_words(campaign, scene, step, notice)
            continue
        saw = []
        slots = []
        for slot, sheet in enumerate(campaign.party.sheets):
            if sheet.hp is not None and sheet.hp <= 0:
                continue
            key = (slot, notice.skill)
            if key not in totals:
                totals[key] = table.check(slot, notice.skill, notice.dc).total
            step.noticing.append((*key, notice.dc, totals[key]))
            if totals[key] >= notice.dc:
                saw.append(campaign.persona(slot).name or sheet.cls.title())
                slots.append(slot)
        if saw:
            step.say(f"  {notice.skill.title()} DC {notice.dc}: "
                     f"{', '.join(saw)}", "roll",
                     f"  Noticed by {', '.join(saw)}:")
            if notice.says:
                step.say(notice.says, "scene")
            if notice.about and notice.says:
                _put_on_record(campaign, scene, notice.about, notice.says,
                               told_by=tuple(saw))
            _in_words(campaign, scene, step, notice, slots)
    if hidden is None:
        return
    # The roll a page asks for here is the one it prints the sentence for, so
    # a character who has already looked does not look again. #1947.
    saw, missed = [], []
    for slot, sheet in enumerate(campaign.party.sheets):
        if sheet.hp is not None and sheet.hp <= 0:
            continue
        key = (slot, hidden.skill)
        if hidden.passive:
            got = passive(table.world, table.eids[slot], hidden.skill)
        else:
            if key not in totals:
                totals[key] = table.check(slot, hidden.skill, hidden.dc).total
            got = totals[key]
        step.noticing.append((*key, hidden.dc, got))
        (saw if got >= hidden.dc else missed).append(slot)
    step.caught = [] if hidden.safe or (hidden.warns and saw) else missed
    step.turned = hidden.turns and bool(saw)


def creep_up(campaign: Campaign, module: Module, scene: Scene, step: Step,
             sharp: int) -> bool:
    """Does the party come up on them unheard? `sharp` is who listens best.

    As the book has it: the worst at Stealth rolls once for everybody, against
    a passive Perception. A room that has seen the party before is on its
    guard. On a scratch board, like `look_round` and for its reasons. #2099.
    """
    if scene.where in {module.scenes[s].where for s in campaign.visited
                       if s in module.scenes}:
        return False
    table = table_mod.lay(campaign.party,
                          seed=seed_for(campaign, scene, "sneak"))
    up = [slot for slot, sheet in enumerate(campaign.party.sheets)
          if sheet.hp is None or sheet.hp > 0]
    if not up:
        return False
    slot = min(up, key=lambda s: passive(table.world, table.eids[s], "stealth"))
    got = table.check(slot, "stealth", sharp).total
    step.crept = (slot, got, sharp)
    who = campaign.persona(slot).name or campaign.party.sheets[slot].cls.title()
    step.say(
        f"  {who} is the loudest: Stealth {got} against {sharp}.", "roll",
        f"  The party tries to come up quietly. {who} is the loudest."
        + ("" if got >= sharp else " They are heard."))
    return got >= sharp


def draw_out(campaign: Campaign, scene: Scene, step: Step, wise: int) -> bool:
    """Do they come out to where the party lies in wait? `wise` is who is hardest to fool.

    A false noise, a call for help: the best at Bluff, against a passive Insight. On a
    scratch board, as `creep_up`. #2404.
    """
    table = table_mod.lay(campaign.party, seed=seed_for(campaign, scene, "draw out"))
    up = [slot for slot, sheet in enumerate(campaign.party.sheets)
          if sheet.hp is None or sheet.hp > 0]
    if not up:
        return False
    slot = max(up, key=lambda s: passive(table.world, table.eids[s], "bluff"))
    got = table.check(slot, "bluff", wise).total
    who = campaign.persona(slot).name or campaign.party.sheets[slot].cls.title()
    step.say(f"  {who} draws them out: Bluff {got} against {wise}.", "roll",
             f"  {who} tries to draw them out." + ("" if got >= wise else
                                                  " They see through it."))
    return got >= wise


def _spot(world: World, position: str, plan: Plan | None) -> frozenset[tuple[int, int]]:
    """The squares a word means in a plain room, or a letter on the page's map."""
    from .objective import area

    return frozenset(plan.at(position) if plan else area(world, position))


def _within(world: World, actor: int, position: str, reach: int,
            plan: Plan | None = None) -> bool:
    """Is this creature near enough to the position word to work on it?

    `objective.area` resolves the word to squares, the same resolver
    `place_features` reuses. **`reach` of 0 asks whether the creature is
    standing in the region**, which is the *on* relationship `#1842` says a
    reach alone cannot express -- a roof that may not hold is the square
    underfoot, a locked door is a square beside you.

    Compared as the actor's own square plus the ring `reach` around it,
    against the region -- the shape `actions._terrain` uses, and for its
    stated reason: a region is much the larger of the two, so walking the
    actor's neighbourhood is the cheaper direction.

    **False for a creature with no position at all**, which cannot happen
    on a fielded board and can on a hand-built one: a creature that is
    nowhere is not standing beside anything.
    """
    from combat_engine.engine.grid import spread

    here = world.get(actor, Position)
    if here is None:
        return False
    squares = _spot(world, position, plan)
    if not squares:
        return False
    near = {here.square} | (set(spread({here.square}, reach)) if reach else set())
    return bool(near & squares)


def _around(world: World, position: str, reach: int,
            plan: Plan | None = None) -> frozenset[tuple[int, int]]:
    """Every square on the board `_within` says yes to."""
    return _ring(world, _spot(world, position, plan), reach)


def _ring(world: World, squares: Iterable[tuple[int, int]],
          reach: int) -> frozenset[tuple[int, int]]:
    """These squares and those within `reach` of them, on the board."""
    from combat_engine.engine.grid import spread

    return frozenset(sq for sq in (spread(set(squares), reach) if reach else squares)
                     if world.grid.inside(sq))


def _beside(world: World, actor: int, squares: Iterable[tuple[int, int]]) -> bool:
    here = world.get(actor, Position)
    return here is not None and bool(here.squares & _ring(world, squares, 1))


def _knack(world: World, actor: int, skill: str) -> int:
    """What they add to the roll: for a skill, or for an ability by its name."""
    from combat_engine.engine import skills

    if skill not in PLAIN:
        return skills.modifier(world, actor, skill) if skill else 0
    ability, stats, mods = PLAIN[skill], world.need(actor, Stats), world.get(actor, Mods)
    key = f"ability:{ability.value}"
    ctx: dict[str, object] = {"actor": actor, "skill": key, "ability": ability.value,
                              "purpose": ""}
    return stats.half_level + stats.mod(ability) + (
        mods.total(key, ctx) + mods.total("ability_check", ctx) if mods else 0)


#: The computer doesn't try to open a gate with a smaller chance than this. Ours.
LONG_SHOT = 0.25


def _obstacle_try(
    encounter: Encounter,
    scene: Scene,
    floor: table_mod.Table,
    actor: int,
    step: Step,
    standards: dict[int, int],
    run_of: dict[int, int],
    opened: set[int],
    still: bool,
    nobody_else: Callable[[], None],
    all_stop: Callable[[str, str], None],
    seat: Seat | None = None,
    working: Working | None = None,
    shut: int = 0,
    uncalled: Collection[str] = (),
    answers: Callable[[str, int], bool] = lambda _name, _by: False,
) -> None:
    """One character's go at an obstacle, paid in actions. `#1837`.

    The twin of `_in_combat_try`, and deliberately built from the same
    parts: `Encounter.spend` takes the cost out of this creature's budget,
    a check it cannot afford is **refused rather than rolled free**, and
    the one-standard-per-round bound is shared with the challenge rather
    than counted separately.

    **Shared, which is the conservative reading and is a choice.** The
    printed argument for the bound is DMG1's *"while some of the PCs deal
    with the attacking monsters, others work to disable or destroy the
    trap"*, and a round in which one character works a lock and another
    works a challenge is two characters not fighting -- which is the thing
    the bound exists to limit. Nothing printed says the two mechanisms
    share a budget, so this is policy and is named as such.

    **The DC is the page's, and `dc.py` only answers when the page gave
    none.** `Obstacle.dc` of zero is the cross-edition case.

    **A failure resets the run**, which is what `needs` means: a metal door
    worked twice without a slip. A challenge's tally accumulates; this one
    does not, and that is the difference between the two mechanisms rather
    than an oversight.

    Does nothing for a creature that is not one of the party's characters,
    because `floor.eids` carries `table.characters()`'s `c:` filter.
    """
    # **Imported here, not at module scope.** `run.py` already reaches
    # `dc` this way, and an import at the top of this file widens what a
    # change to it costs to gate.
    from combat_engine.dc import dc as printed_dc
    from combat_engine.engine import skills
    from combat_engine.engine.query import can_act

    if actor not in set(floor.eids) or not can_act(encounter.world, actor):
        return
    for i, obstacle in enumerate(scene.obstacles):
        if i in opened or (obstacle.stops and not still):
            continue
        if obstacle.breaks and (working is None or working.over):
            continue
        if obstacle.opens and encounter.world.get(shut, Barrier) is None:
            continue
        if obstacle.calls and obstacle.calls not in uncalled:
            continue        # never coming, or here already
        if obstacle.weakens and not weaken_mod.whom(encounter.world, obstacle.weakens):
            continue
        # The computer only works at what the page gives something for. To end
        # the fight, or for its own sake, is for a player to choose. #1929.
        if not (obstacle.stops or obstacle.throws or obstacle.breaks or obstacle.opens
                or obstacle.calls or obstacle.weakens) and (
                seat is None or not seat.holds(actor)):
            continue
        bonus = _knack(encounter.world, actor, obstacle.skill)
        want = obstacle.dc or printed_dc(scene.level or encounter.world.round)
        if obstacle.opens and obstacle.skill:
            # Nobody is asked to do what no roll of theirs could, and the computer
            # does not spend its turns on a long shot. #2223.
            odds = Way(obstacle.what, obstacle.action, obstacle.skill, bonus, want).odds
            if not odds or (odds < LONG_SHOT and (seat is None or not seat.holds(actor))):
                continue
            if not obstacle.position:
                gate = encounter.world.need(shut, Barrier).squares
                if not _beside(encounter.world, actor, gate):
                    step.obstacle_unreachable += 1
                    if seat is not None and seat.holds(actor):
                        seat.far(actor, Way(obstacle.what, obstacle.action, obstacle.skill),
                                 _ring(encounter.world, gate, 1))
                    continue
        if obstacle.weakens and obstacle.position and not (
                seat is not None and seat.holds(actor)) and (
                obstacle.action != "standard"
                or not standards.get(encounter.world.round, 0)):
            weaken_mod.walk_to(encounter, actor, _around(
                encounter.world, obstacle.position, obstacle.reach, scene.map),
                ActionType(obstacle.action))
            if not can_act(encounter.world, actor):
                return
        # **A located obstacle is only workable from near it**, which is the
        # half `#1842` filed as missing: without this the party opens a
        # specific door from anywhere on the board. `reach` of 0 means
        # standing IN it -- deliberately *not* clamped the way
        # `actions._terrain` clamps a zone's, because that clamp is exactly
        # why `Feature.reach` has to refuse 0 and the two fields then mean
        # different things on purpose.
        if obstacle.position and not _within(encounter.world, actor,
                                             obstacle.position,
                                             obstacle.reach, scene.map):
            # **Said, not silently skipped.** `#1107`'s call for a terrain
            # power that could be used and not reached: a character who
            # cannot get to the door hears so, because a check that never
            # appears reads as a module that forgot to write it.
            step.obstacle_unreachable += 1
            # A player is shown where instead, and not told of each of the others. #2241.
            if seat is not None:
                if seat.holds(actor):
                    seat.far(actor, Way(obstacle.what, obstacle.action, obstacle.skill),
                             _around(encounter.world, obstacle.position, obstacle.reach,
                                     scene.map))
                continue
            step.say(
                f"  {obstacle.what}: too far to work on from here"
                + (" -- it has to be worked from in it"
                   if not obstacle.reach else ""),
                "note",
                f"  {obstacle.what[:1].upper()}{obstacle.what[1:]}: too far away to work on "
                "from here.",
            )
            continue
        cost = ActionType(obstacle.action)
        if not encounter.can_spend(actor, cost):
            # **Counted, because this is the refusal the printed rule
            # asks for** -- a check it cannot afford is not rolled free.
            step.obstacle_unaffordable += 1
            continue
        if (obstacle.action == "standard"
                and standards.get(encounter.world.round, 0) >= 1):
            continue
        aim = None
        if obstacle.throws:
            aim = thrown_mod.best(encounter.world, actor, obstacle.throws)
            asked = seat is not None and seat.holds(actor)
            if aim is None or not (asked or aim.gain >= thrown_mod.WORTH):
                continue
        if seat is not None and seat.holds(actor) and seat.offer(actor, [Way(
                obstacle.what, obstacle.action, obstacle.skill,
                bonus, want if obstacle.skill else 0,
                aim.foes + aim.friends if aim else ())]) is None:
            continue

        def given(obstacle: Obstacle = obstacle, i: int = i,
                  aim: thrown_mod.Aim | None = aim) -> None:
            if obstacle.throws and aim is not None:
                run_of[i] = 0
                if obstacle.once:
                    opened.add(i)
                _lets_go(encounter.world, obstacle.throws, aim, step)
            elif obstacle.calls:
                if answers(obstacle.calls, actor):
                    opened.add(i)
                    step.obstacles_open.append(obstacle.what)
                    step.say(f"{obstacle.calls} answers the call.", "scene", obstacle.says)
                else:
                    step.say(f"{obstacle.calls} finds no room to come in.", "note")
            else:
                _gives(obstacle, i, step, opened, nobody_else, all_stop, working)
                if obstacle.weakens:
                    step.say(f"Weaker, {obstacle.weakens.foe}: {obstacle.what}.", "scene",
                             obstacle.weakens.says)
                    weaken_mod.strike(encounter.world, actor, obstacle.weakens, obstacle.what)
                if obstacle.opens and bars_mod.away(encounter.world, shut):
                    step.say(f"Opened: {obstacle.what}.", "scene", obstacle.opens)

        if not encounter.spend(actor, cost,
                               purpose=f"obstacle:{obstacle.skill or obstacle.what}"):
            step.obstacle_unaffordable += 1
            continue
        if obstacle.action == "standard":
            standards[encounter.world.round] = standards.get(
                encounter.world.round, 0) + 1
            # **Recorded on the Step beside the challenge's**, because the
            # bound is *shared*: a round holding one of each has spent two
            # standards, and a reader counting only the challenge's would
            # see one. The field is named for the challenge because that is
            # what first needed it.
            step.challenge_standards.append(encounter.world.round)
            step.standard_spenders.append((encounter.world.round, actor))
        if not obstacle.skill:
            run_of[i] = run_of.get(i, 0) + 1
            step.obstacle_rolls.append((actor, obstacle.what, "", True))
            done = run_of[i] >= obstacle.needs
            tally = "" if done else f" ({run_of[i]} of {obstacle.needs})"
            step.say(f"  {obstacle.what}: done, no roll{tally}", "roll",
                     f"  {obstacle.what[:1].upper()}{obstacle.what[1:]}{tally}.")
            if done:
                given()
            return
        why = f"obstacle: {obstacle.what}"
        got = skills.ability_check(
            encounter.world, actor, PLAIN[obstacle.skill], want, purpose=why
        ) if obstacle.skill in PLAIN else skills.check(
            encounter.world, actor, obstacle.skill, want, purpose=why)
        step.obstacle_rolls.append(
            (actor, obstacle.what, obstacle.skill, bool(got.success)))
        if got.success:
            run_of[i] = run_of.get(i, 0) + 1
        else:
            # Consecutive, so a slip puts it back to nothing.
            run_of[i] = 0
        done = run_of.get(i, 0) >= obstacle.needs
        step.say(
            f"  {obstacle.skill.title()} DC {want} on {obstacle.what}: "
            f"{'success' if got.success else 'failure'}"
            + (f" ({run_of.get(i, 0)} of {obstacle.needs} in a row)"
               if obstacle.needs > 1 and not done else "")
            + (" -- it gives" if done else ""),
            "roll",
            f"  {obstacle.skill.title()} on {obstacle.what}: "
            + ("it gives." if done else "that helps, but it holds."
               if got.success else "it holds."),
        )
        if done:
            given()
        # **One obstacle per turn.** A character who has paid a minor for a
        # lock has not thereby earned a free go at the wall beside it.
        return


def _gives(obstacle: Obstacle, i: int, step: Step, opened: set[int],
           nobody_else: Callable[[], None],
           all_stop: Callable[[str, str], None],
           working: Working | None = None) -> None:
    """It is done, and where it holds back arrivals nobody else comes. #2018."""
    opened.add(i)
    step.obstacles_open.append(obstacle.what)
    if obstacle.ends:
        nobody_else()
        all_stop(f"The fight is over: {obstacle.what}.", obstacle.ends)
    elif obstacle.breaks and working is not None:
        working.broken = True
        step.say(f"Broken, {working.rite.about}: {obstacle.what}.", "scene",
                 obstacle.breaks)
    elif obstacle.stops:
        nobody_else()
        step.say(f"Nobody else will come: {obstacle.what}.", "note",
                 "That stops them. Nobody else is coming.")


def place_features(world: World, scene: Scene) -> list[str]:
    """Put the scene's terrain powers on the floor. Returns what was laid.

    `#1107`. `#980` built the mechanism and nothing placed one, so a
    terrain power could be used and could not be reached:
    `Zones.create(power=...)` is the writer and its only caller was a
    driver rule.

    **A named function rather than four lines inside `_fight`**, for the
    reason `field_allies` and `survivors` both record: the board does not
    outlive the fight, so a driver asserting on the outcome cannot tell a
    placer that ran from one that did not. Through this, "the region is
    there", "it carries the ref" and "it is where the author said" are all
    assertable against the code that runs.

    **A scene's dressing and never the board dresser.** `#1083`'s ruling
    is that terrain lives in modules and only in modules;
    `content.terrain.dress` runs on every audit board and every `replay`
    fixture, so a terrain power placed there would be a free attack on
    every recorded fight -- a balance change wearing a wiring fix.

    `objective.area` resolves the position word, reused rather than
    re-derived: an author knows "the west end" and does not know the board
    is 16x12.

    Returns the refs actually laid, which may be fewer than asked for: a
    position that resolves to no squares on this board lays nothing, and
    that is said rather than silently skipped.
    """
    from combat_engine.engine.durations import When

    laid: list[str] = []
    for feature in scene.features:
        squares = area(world, feature.position)
        if not squares:
            continue
        world.zones.create(
            0, feature.ref, squares, When.ENCOUNTER,
            power=feature.ref,
            power_uses=feature.uses,
            power_reach=feature.reach,
        )
        laid.append(feature.ref)
    return laid


def still_beside(campaign: Campaign, scene: Scene) -> tuple[FoeSpec, ...]:
    """Its allies, less those who died in the fight they come from. #2017.

    And less those the party never took along, or sent away.
    """
    out = []
    for one in scene.allies:
        if ((one.comes_if and not _happened(campaign, one.comes_if))
                or _happened(campaign, one.unless)):
            continue
        if one.lived:
            left = campaign.beside.get(one.lived, {}).get(one.name, 0)
            one = replace(one, count=min(one.count, left))
        if one.name in (been := campaign.beside.get(scene.id, {})):
            # This fight again, with whoever is left of them. #2304.
            one = replace(one, count=min(one.count, been[one.name]))
        if one.count:
            out.append(one)
    return tuple(out)


def mount_up(world: World,
             foes: list[tuple[int, Reflavour]]) -> tuple[dict[int, int], list[str]]:
    """Whoever `rides` starts on the back of one of those, in its space. #2392.

    Returns `rider -> mount`, and what to say of a pair the rules don't allow: whoever
    stood in for one of them may have come out too small to carry the other.
    """
    pairs: dict[int, int] = {}
    said: list[str] = []
    for eid, f in foes:
        if not f.rides:
            continue
        beast = next((e for e, g in foes if g.name.lower() == f.rides.lower()
                      and may_ride(world, eid, e)), None)
        if beast is None:
            said.append(f"{f.name} starts on foot: {f.rides} can't carry them")
            continue
        world.grid.lift(eid)
        # Not put on the grid: a rider shares its mount's squares, as when it's carried.
        world.need(eid, Position).square = world.need(beast, Position).square
        Cast(world=world, me=eid, ref="action:mount").ride(on=beast)
        pairs[eid] = beast
    return pairs, said


def _on_the_riders_count(world: World, encounter: Encounter, pairs: dict[int, int]) -> None:
    """A mount acts on its rider's initiative, in a turn of its own."""

    def told(_ev: InitiativeRolled) -> None:
        for rider, beast in pairs.items():
            if not encounter.started:
                world.need(beast, Initiative).rolled = world.need(rider, Initiative).rolled

    if pairs:
        world.bus.on(InitiativeRolled, told, late=True)


def _in_their_turn(world: World, encounter: Encounter,
                   foes: list[tuple[int, Reflavour]]) -> None:
    """Whoever `goes_after` others gets the place right behind the last of them.

    Asked again after each opening roll is told, since a card may answer one by
    changing it, and the order is read off once they are all in.
    """
    wait = [(eid, [e for e, g in foes if g.name.lower() == f.goes_after.lower()])
            for eid, f in foes if f.goes_after]

    def told(_ev: InitiativeRolled) -> None:
        for eid, them in wait:
            if them and not encounter.started:
                world.need(eid, Initiative).rolled = min(
                    world.need(e, Initiative).rolled for e in them) - 1

    if wait:
        world.bus.on(InitiativeRolled, told, late=True)


def field_allies(world: World, dressed: Dressed,
                 names: dict[int, str] | None = None,
                 plan: Plan | None = None) -> list[str]:
    """Put the module's own allies on the party's side. #961.

    **A named function rather than six lines inside `_fight`, and the
    reason is the one `Step.stood` already records**: a driver that spawns
    an ally itself proves the spawn works while `_fight` quietly does
    something else, which is exactly what five green plants showed here.
    Through this, "on the PC side", "in the party's band" and "dressed the
    way the module asked" are all assertable against the code that runs.

    Returns the refs that **actually** stood up, which may be fewer than
    asked for: the party's band fills like any other. `names` is filled
    with the module's name for each one that stood.

    Placed in the party's band rather than the opposition's -- an ally
    that walked on among the creatures it came to fight would be
    surrounded before it acted.

    `Side(team=Team.PC)` on a monster row is a thing the board already
    supports, and both `harvest` and `table.characters` filter on a
    `c:<class>` ref so a PC-side non-character does not count as a sheet
    (#797). So an ally takes no wear out of the fight and cannot be
    mistaken for a character.
    """
    from combat_engine.content import loader
    from combat_engine.engine.movement import make_room

    stood: list[str] = []
    if not dressed.allies:
        return stood
    many = len(dressed.allies)
    called = dressed.ally_names or [""] * len(dressed.allies)
    spots = plan.for_allies(world, called) if plan else arrival_squares(
        world, many, party=True)
    for ref, flavour, square, name in zip(
            dressed.allies, dressed.ally_flavours, spots, called, strict=False):
        eid = loader.spawn(world, ref, square, team=Team.PC)
        if not make_room(world, eid):
            world.despawn(eid)          # too big for what is left. #1887
            continue
        apply_flavour(world, eid, flavour)
        stood.append(ref)
        if names is not None and name:
            names[eid] = name
    return stood


def still_hurt(world: World, eid: int, hp: int) -> None:
    """It ran with this many hit points; 0 if it has slept since. #2100."""
    health = world.need(eid, Health)
    if hp:
        health.hp = min(health.hp, hp)


def _new_day(campaign: Campaign) -> None:
    """Whoever nobody asks makes other spells ready. The player's own heroes are asked, on
    the page. Each night has its own dice, so a story played again draws the same. #2581."""
    for slot, sheet in enumerate(campaign.party.sheets):
        if campaign.controls(slot) != "human" and not sheet.down:
            draw_ready(sheet, Random(
                f"{campaign.seed}:{campaign.module}:ready:{campaign.rests}:{slot}"))


def they_sleep_too(campaign: Campaign) -> None:
    """The party's night is a night for whoever got away as well. #2100."""
    for away in campaign.fled.values():
        for name, hps in away.items():
            away[name] = [0] * len(hps)


def turned_up(
    campaign: Campaign, module: Module, scene: Scene, level: int,
) -> tuple[Dressed, list[tuple[str, str, int]]]:
    """Whoever ran from the fights this scene was warned by. #2098.

    Taken off the campaign's list, so nobody is met twice. Drawn from the
    fight they ran from, with its own dice, so each is who it was there. The
    second list says where each was on it: the fight, the name, and the hit
    points it ran with.
    """
    out, whence = Dressed(), []
    warned = scene.warned
    if warned is None or not warned.join:
        return out, whence
    for one in warned.by:
        away = campaign.fled.get(one, {})
        came = module.scene(one)
        lines = []
        for spec in came.foes:
            many = min(spec.count, len(away.get(spec.name, ())))
            if many and warned.brings(spec.name):
                lines.append(replace(
                    spec, count=many, at=1, every=0, until=0, when=None,
                    needs=(), stands=None, goes_after=""))
        if lines:
            drew = resolve(
                replace(came, foes=tuple(lines), allies=(), traps=()),
                party_level=level, draw=_stream(campaign, came, "cast"),
                party_size=len(campaign.party.sheets),
                stated_size=module.party_size)
            out.refs += drew.refs
            out.flavours += drew.flavours
            for flavour in drew.flavours:
                whence.append((one, flavour.name, away[flavour.name].pop(0)))
    return out, whence


def reinforce(
    world: World, encounter: Encounter, waves: list, round_now: int,
    called: Callable[[int, str], None] | None = None,
    plan: Plan | None = None, behind: int | None = None,
) -> list[tuple[str, bool]]:
    """Walk every wave due this round onto the board. #962.

    Returns `(ref, worth)` per creature that actually arrived, which is not
    always every creature the wave names -- the module only lets them in
    where there is room, and a full board turns an arrival away.

    **Three things have to happen or an arrival is scenery.** `loader.spawn`
    alone makes an entity that is not in the initiative order, so it stands
    there and never acts -- the lesson `Cast.summon`'s docstring already
    records. The flavour has to be applied or the module's own word for the
    creature is lost on everything after round 1. And `join(beside=)` is
    the module's *"act on the same turn as the others"*: given an existing
    creature's slot the count is copied rather than rolled, so a wave does
    not arrive in a different part of the round each time.

    `beside` is the **first** enemy still in the order rather than any of
    them, so the whole wave lands on one count and two creatures of the
    same kind do not act half a round apart. `behind` names another, and the
    wave is 1 lower than that one for good.
    """
    from combat_engine.content import loader
    from combat_engine.engine.movement import make_room

    arrived: list[tuple[str, bool]] = []
    due = [wave for wave in waves if wave.due(round_now)]
    if not due:
        return arrived
    beside = next(iter(_enemy_eids(world)), None)
    for wave in due:
        over = wave.flavour.stands == (OVER, "")
        squares = plan.come_in(
            world, len(wave.refs), wave.flavour.name, wave.square, wave.flavour.spot) if plan else (
            over_the_wall if over else arrival_squares)(world, len(wave.refs))
        for ref, square in zip(wave.refs, squares, strict=False):
            eid = loader.spawn(world, ref, square, team=Team.ENEMY)
            if not make_room(world, eid):
                world.despawn(eid)      # too big for what is left. #1887
                continue
            heights_mod.settle(world, [eid])
            apply_flavour(world, eid, wave.flavour)
            if wave.flavour.apart:
                world.add(eid, Apart())
            if wave.whence:
                world.add(eid, Guest(*wave.whence))
                still_hurt(world, eid, wave.whence[2])
            if called and (name := wave.name or wave.flavour.name):
                called(eid, name)
            # One who has just noticed rolls for itself.
            encounter.join(eid, beside=None if wave.square else (
                beside if behind is None else behind))
            if behind is not None:
                # The place is behind them already. This is for who joins later.
                world.need(eid, Initiative).rolled -= 1
            arrived.append((ref, wave.worth))
    take_sides(world)
    return arrived


def survivors(
    refs: list[str], flavours: list, cleared: dict[str, int],
) -> tuple[list[str], list, list[str]]:
    """Take the already-dead off a roster. Returns `(refs, flavours, gone)`.

    **A named function rather than six lines inside `_fight`, and the
    reason is that the six lines were untestable.** `cast_list` never
    returns the same ref twice for a generated roster -- measured across
    five seeds -- so through `_fight` the count-per-ref behaviour is
    indistinguishable from a set of cleared scenes, and a plant that
    replaced the decrement with nothing stayed green. The distinction is
    the whole point of the field: a scene fielding three of one creature
    that lost two must field **one**, which "this scene is cleared" cannot
    say. #970.

    `refs` and `flavours` run parallel and are zipped together twice
    downstream, so both are filtered in step -- dropping a ref without its
    flavour would dress a survivor as whatever died.
    """
    budget = dict(cleared)
    keep_refs: list[str] = []
    keep_flavours: list = []
    gone: list[str] = []
    for ref, flavour in zip(refs, flavours, strict=False):
        if budget.get(ref, 0) > 0:
            budget[ref] -= 1
            gone.append(ref)
        else:
            keep_refs.append(ref)
            keep_flavours.append(flavour)
    return keep_refs, keep_flavours, gone


def still_to_come(
    waves: list[Wave], cleared: dict[str, int], gone: list[str],
) -> tuple[list[Wave], list[str]]:
    """Take the already-dead off the late arrivals. Returns `(waves, gone)`.

    `gone` in is who `survivors` took off the opening board, so a death is
    spent once. A repeating wave is opened out into one wave per round first:
    its dead came from some of its rounds and not from all of them.
    """
    budget = dict(cleared)
    for ref in gone:
        budget[ref] = budget.get(ref, 0) - 1
    left: list[Wave] = []
    late: list[str] = []
    for wave in waves:
        for due in range(wave.at, max(wave.at, wave.until) + 1):
            if wave.when is None and not wave.due(due):
                continue
            refs, _, dead = survivors(
                list(wave.refs), [None] * len(wave.refs), budget)
            for ref in dead:
                budget[ref] -= 1
            late += dead
            if refs:
                left.append(replace(
                    wave, at=due, every=0, until=0, refs=tuple(refs)))
    return left, late


def record_fallen(
    cleared: dict[str, dict[str, int]], scene_id: str, fallen: dict[str, int],
) -> None:
    """Add a fight's dead to what this scene has already lost.

    **Accumulated, not replaced**, so a scene cleared over two visits stays
    clear. Named for the same reason `survivors` is: through `_fight` no ref
    dies twice, so a plant that overwrote the tally could not be caught.
    """
    if not fallen:
        return
    book = cleared.setdefault(scene_id, {})
    for ref, count in fallen.items():
        book[ref] = book.get(ref, 0) + count


def quests(campaign: Campaign, module: Module, scene: Scene,
           made: Step) -> None:
    """Offer, complete and fail the module's quests. #940.

    The DMG lists quests first among what an adventure is made of and the
    converted adventure prints two; nothing carried either, so both
    awarded nothing and nothing recorded whether the party had done them.

    Three things happen here, in this order:

    * a quest whose `offered_by` is this scene becomes **open**, which may
      be any kind of scene -- the module grants one mid-combat, so keying
      this on a roleplay scene would miss it;
    * an **open** quest whose `done_when` matches this scene, or an
      affordance the party won in it, becomes done;
    * every quest that one `fails` becomes failed, which is why a quest
      has a state rather than a flag.

    **Said out loud**, because the point of carrying a quest is that the
    player can see it: *"don't be shy about letting the players know what
    their quests are [...] that avoids searching for the fun."*

    The XP is paid here, and `reward` applies a level it brings.
    """
    if not module.quests:
        return
    won = {r.affordance for r in (made.played.beats[-1].rulings
                                  if made.played and made.played.beats
                                  else []) if r.won}
    if made.played is not None:
        won |= set(made.played.found)

    for quest in module.quests:
        state = campaign.quests.get(quest.id, "")
        if not state and quest.offered_by == scene.id:
            campaign.quests[quest.id] = state = "open"
            made.say(
                quest.says or f"New {quest.kind} quest: {quest.id}.",
                "note",
                quest.says or f"A new quest: {plain.words(quest.id)}.",
            )
        elif not state and not quest.offered_by:
            # A quest the party starts with is open from the first scene
            # it could be finished in, which keeps a module that states no
            # `offered_by` working without a separate "start" hook.
            campaign.quests[quest.id] = state = "open"

        if state != "open":
            continue
        if (quest.keeps in made.lost_allies
                and quest.done_when == scene.id):
            campaign.quests[quest.id] = "failed"
            made.say(f"Quest failed: {quest.id} -- {quest.keeps} died.", "note",
                     f"Quest failed: {plain.words(quest.id)}. "
                     f"{quest.keeps} is dead.")
            continue
        if quest.keeps in made.uncalled and quest.done_when == scene.id:
            continue        # kept from nothing: they were never in it
        # A fight or a challenge has to be won. #1975.
        here = quest.done_when == scene.id and (
            scene.kind not in ("combat", "skill_challenge")
            or made.outcome == "won")
        if not here and quest.done_when not in won:
            continue
        campaign.quests[quest.id] = "done"
        # **The module's own figure wins, and divides by its kind.** An
        # adventure prints a quest's XP, so a stated number is better
        # evidence than the printed rate -- but *how* it divides is the
        # rule's to decide, not the module's. **The figure is the whole
        # party's**: a printed "2nd-level major quest (625 XP)" is five
        # monsters at 125. So a major quest pays each hero one share of the
        # party the book was written for, whatever the size of this one, and
        # a minor one is split. #967, #1976.
        paid = xp_mod.for_quest(quest.kind, scene.level or module.party_level)
        if quest.xp:
            paid = xp_mod.Award(
                "quest",
                each=xp_mod.share(quest.xp, module.party_size)
                if quest.kind == "major" else 0,
                total=quest.xp,
                why=f"the module's own figure for {quest.id}",
            )
        got = xp_mod.pay(campaign.party.sheets, paid,
                         heads=len(campaign.party.sheets) + len(made.buried))
        made.say(
            f"Quest done: {quest.id} ({got.each} XP each -- {paid.why}).",
            "note",
            f"Quest done: {plain.words(quest.id)}. Each of the party earns "
            f"{got.each} XP.",
        )
        if quest.coins:
            each = _share(campaign, quest.coins)
            made.say(f"Paid for {quest.id}: {quest.coins} gp, {each} each.", "note",
                     f"The party is paid {quest.coins:,} gold for it. That is {each:,} "
                     "gold each.")
        for other in quest.fails:
            if campaign.quests.get(other) == "open":
                campaign.quests[other] = "failed"
                made.say(
                    f"Quest failed: {other} -- finishing {quest.id} ruled "
                    "it out.",
                    "note",
                    f"Quest over: {plain.words(other)}. Finishing the other "
                    "one ended it.",
                )


def _grow(campaign: Campaign, slot: int, owe: bool) -> chargen.Character:
    """One level for one hero, written onto its sheet. Raises at the top level.

    The dealer picks. With `owe`, a hero a person plays is owed the choice, and
    `settle` puts their picks in place of these. #2124.
    """
    from . import maker

    sheet = campaign.party.sheets[slot]
    up = maker.level_up(sheet, maker.take_default, seed=campaign.seed)
    if owe and campaign.controls(slot) == "human" and not sheet.owed:
        sheet.owed = sheet.choosable()
    sheet.grow(up)
    if up.level == 2:
        sheet.fit_out(campaign.seed)
    return up


def owing(campaign: Campaign) -> int | None:
    """The first hero whose player has a level to choose for, or `None`."""
    return next((i for i, s in enumerate(campaign.party.sheets) if s.owed), None)


def settle(campaign: Campaign, slot: int, up: chargen.Character | None) -> None:
    """The player's picks for the first level this hero is owed, in place of the
    dealer's. `None` leaves it to the dealer. What the hero has gone through since,
    and what they have found, stays. #2124."""
    from . import maker

    sheet = campaign.party.sheets[slot]
    hero, level = sheet.before, sheet.level
    hero.grow(up or maker.level_up(hero, maker.take_default, seed=campaign.seed))
    # A second level earned at the same time is asked about next, from here.
    sheet.owed = hero.choosable() if hero.level < level else {}
    while hero.level < level:
        hero.grow(maker.level_up(hero, maker.take_default, seed=campaign.seed))
    sheet.grow(hero.character)


def reward(campaign: Campaign, module: Module, scene: Scene,
           made: Step, owe: bool = False) -> None:
    """Pay what the scene was worth, and say when somebody is ready. #967.

    > *Experience points (XP) are the fundamental reward of the game, just
    > as encounters are the building blocks of adventures and campaigns.
    > Every encounter comes with an experience reward to match its
    > difficulty.*

    Three sources pay here -- a combat encounter, a skill challenge, and
    DMG2's drama reward -- and the fourth, a quest, pays in `quests` above
    because that is where a quest is completed.

    **An encounter has to be overcome, and overcoming is not killing.**
    *"Killing, routing, or capturing"* all count, so this reads
    `made.outcome` rather than who was left standing: #964 put the scene's
    objective behind that word, and hanging the award off a wiped board
    would refuse XP to a party that achieved exactly what the module asked
    for.

    **And a risk of failure is what makes something an encounter at all**:

    > *Remember that an encounter, by definition, has a risk of failure. If
    > that risk isn't present, it's not an encounter, and the characters
    > don't earn XP.*

    Which is why god mode pays **nothing**: `_win` fields no creatures and
    rolls nothing, so there is no opposition to be worth anything and no
    risk to have run. That falls out of `made.enemies` being empty rather
    than being special-cased, and it is the right answer rather than a
    convenient one.

    **`Step.clean` is deliberately not read.** #964 recorded it saying the
    thing that would pay for it is this award -- and nothing printed pays
    more for a clean win. An encounter is worth its monsters whether or not
    anybody went down. Inventing a bonus here would be this component's own
    warned-against failure, so the field stays unspent and this paragraph
    is why.
    """
    if (scene.kind == "combat" and made.outcome == "won"
            and scene.id not in campaign.won):
        campaign.won.append(scene.id)
    if (scene.kind == "skill_challenge" and made.outcome == "lost"
            and scene.id not in campaign.lost):
        campaign.lost.append(scene.id)
    if (scene.kind == "skill_challenge" and made.outcome == "won"
            and scene.on_failure and scene.on_failure not in campaign.won):
        # Talked round is as good as beaten, for a night that waits on it. #2237.
        campaign.won.append(scene.on_failure)
    level = scene.level or module.party_level
    earned: list[xp_mod.Award] = []

    # Crept past at a risk is overcome too. #1795.
    if scene.kind == "combat" and made.outcome in ("won", "past") and made.enemies:
        # **Reinforcements the module says are worth something, and only
        # those.** The adventure states its own cutoff, counting only
        # its earliest waves toward the reward, and that is what keeps a
        # ten-round wave fight from being worth an arbitrary amount. #962.
        fought = made.enemies + made.arrived_worth + made.prevented
        shook = scene.quake.xp if scene.quake is not None else 0
        total = xp_mod.for_creatures(fought) + xp_mod.for_traps(made.armed) + shook
        earned.append(xp_mod.Award(
            "encounter", each=0, total=total,
            why=f"{len(fought)} creatures overcome"
                + (f", {len(made.arrived_worth)} of them reinforcements"
                   if made.arrived_worth else "")
                + (f", {len(made.prevented)} of them kept from coming"
                   if made.prevented else "")
                + (f", and {len(made.armed)} trap(s)" if made.armed else "")
                + (", and an earthquake" if shook else ""),
        ))
    elif scene.kind == "puzzle" and made.outcome == "solved" and (
            scene.puzzle is None or scene.puzzle.worth):
        # **Priced as a SOLO monster, which is printed.** DMG chapter 7:
        # *"If a puzzle constitutes an encounter, treat it as a monster. If
        # the puzzle is the entire encounter, treat it as a solo monster."*
        # A `puzzle` scene is the whole encounter by construction -- the
        # kind refuses `foes` -- so the solo reading is the one that
        # applies, and `story.WORTH["solo"]` is already 5.0.
        #
        # **`standard(level) * 5`, not `WORTH` applied to a creature.**
        # `for_creatures` reads each creature's own printed XP precisely
        # because a solo's row already carries the multiplier, so routing a
        # puzzle through it would need a creature there is none of. Five
        # standards of its level is the same number by the printed
        # arithmetic and needs no fictional monster. #960, #967.
        #
        # Only when SOLVED, for the reason the whole award section rests
        # on: *"an encounter, by definition, has a risk of failure. If that
        # risk isn't present, it's not an encounter."* A puzzle the party
        # walked away from was not overcome.
        earned.append(xp_mod.Award(
            "puzzle", each=0,
            total=xp_mod.standard(level) * 5,
            why=f"solved; priced as a solo monster of level {level}",
        ))
    elif scene.kind == "skill_challenge" and (
            made.outcome == "won" or scene.xp_if_lost):
        # **A lost challenge pays nothing unless its page says it does, which
        # is a reading and not a quotation.** The page prices a challenge as
        # monsters of its level and says an encounter with no risk of failure
        # earns nothing; it does not print what a *failed* challenge is
        # worth. Camille's ruling that a lost challenge must not stop the
        # plot is honoured by `charge` -- the party moves on and pays a cost
        # -- and paying full XP for losing would make the cost the only
        # difference between winning and not. One converted page does print
        # that it pays anyway, and `Scene.xp_if_lost` is that page's. #1931.
        earned.append(xp_mod.Award(
            "challenge", each=0,
            # The page's own figure, for one that wins a fight by talking. #2237.
            total=scene.xp or xp_mod.for_challenge(level, scene.complexity),
            why="as printed" if scene.xp else
                f"complexity {scene.complexity} at level {level}",
        ))
    if campaign.drama and made.played is not None:
        drama = xp_mod.drama(made.played, level)
        if drama is not None:
            earned.append(drama)

    # **An ally takes a share.** *"When a nonplayer character participates
    # in an encounter, that character earns an equal share of experience
    # points"* -- so four characters with two allies divide by six, and
    # the two shares the allies earn are paid to nobody. #961.
    # Unless the page says its allies cost the party none. #2017.
    # **The dead were there too**, and are out of the party by now. #2077.
    heads = len(campaign.party.sheets) + len(made.buried) + (
        len(made.allies) if any(a.worth for a in made.scene.allies) else 0)
    for award in earned:
        if award.total <= 0:
            continue
        got = xp_mod.pay(campaign.party.sheets, award, heads=heads)
        made.say(
            f"{award.source.capitalize()}: {got.each} XP each "
            f"({award.why}).",
            "note",
            f"Each of the party earns {got.each} XP"
            + (" for trying." if award.source == "challenge"
               and made.outcome != "won"
               else f"{_EARNED_BY.get(award.source, '')}."),
        )

    # **Applied now, which is `#1013`.** This said *"advancement is not
    # implemented"* and narrated the threshold once -- `xp.ready` had been
    # answering True for as long as it existed and nothing acted on it.
    #
    # `chargen.advance` is the mechanism and the division is unchanged:
    # this decides WHEN (the threshold is crossed and this character has
    # not already taken it) and `chargen` decides WHAT. The sheet's own
    # fields are what carry the new level into the next fight, so the
    # write is three of them and not a re-deal.
    #
    # **`advanced` is a RECORD, not a gate, and that is `#1836`.** It
    # held character indices and was tested with `in`, so the first
    # level a character took blocked every later one: **a character
    # could advance exactly once per campaign, ever.** A ten-chapter
    # adventure written for levels 1 to 9 needs nine of them, and the
    # 2e module wiped its party in chapter 2 against creatures its own
    # pages ask for.
    #
    # The guard was vestigial by then. It was written when nothing
    # applied a level, so the threshold stayed crossed and the line
    # repeated every scene; `chargen.advance` now writes `sheet.level`
    # (`#1013`), so `xp.ready` compares against the NEW threshold and
    # that alone stops the same level being taken twice. The list only
    # ever blocked.
    #
    # **One level per character per scene boundary** falls out of the
    # loop shape -- one pass per sheet -- so a character that has
    # earned three levels takes them over three boundaries rather than
    # silently in one. That is the printed pacing and it needs no
    # counter.
    #
    # Still appended, so the field keeps its save format and becomes a
    # record of who has ever gained a level -- which a report can use.
    for i, sheet in enumerate(campaign.party.sheets):
        if not xp_mod.ready(sheet):
            continue
        if i not in campaign.advanced:
            campaign.advanced.append(i)
        want = sheet.level + 1
        feats, powers = set(sheet.feats), set(sheet.powers)
        try:
            up = _grow(campaign, i, owe)
        except ValueError as refused:
            # **The ceiling is a real answer and is said out loud.** A
            # heroic corpus has nothing above 10, so a character that
            # earns an 11th level keeps playing at 10 -- which is the old
            # behaviour, now for a stated reason rather than for a missing
            # function.
            made.say(
                f"{sheet.cls} has {sheet.xp} XP and has earned level "
                f"{want}, and {refused}",
                "note",
                f"{_who(campaign, i)} has earned level {want}, but level "
                f"{sheet.level} is as high as this game goes.",
            )
            continue
        # A player has still to choose, so what they gain is not said yet.
        gained_feats = [f for f in up.feats if f not in feats and not sheet.owed]
        gained_rows = [p for p in up.powers if p not in powers and not sheet.owed]
        made.say(
            f"{sheet.cls} reaches level {up.level}"
            + (f", taking {len(gained_feats)} feat(s)" if gained_feats else "")
            + (f" and {len(gained_rows)} new power(s)" if gained_rows else "")
            + ".",
            "note",
            f"{_who(campaign, i)} reaches level {up.level}"
            + (", with " + plain.listed(
                ([plain.some(len(gained_feats), "new feat")]
                 if gained_feats else [])
                + ([plain.some(len(gained_rows), "new power")]
                   if gained_rows else []))
               if gained_feats or gained_rows else "")
            + ".",
        )


def hoard(campaign: Campaign, module: Module, scene: Scene,
          made: Step, picks: bool = False) -> None:
    """What the party finds here, and more of it when it is behind. #1930.

    > *"The book. For modules converted from 2e I don't thik it can convert
    > treasure directly. I think 4e also has an expected wealth by level,
    > and we should adjust treasure parcels if the party starts to fall
    > behind."*

    So a book that prints treasure is followed, scene by scene, and one that
    prints none gets made-up parcels. Either way a won fight adds gold when
    what the party has found is short of what the game expects.
    """
    sheets = campaign.party.sheets
    if made.outcome == "lost" or not sheets:
        return
    ahead = max(sheets, key=lambda s: (s.level, s.xp))
    if not campaign.began:
        # A save from before this was counted. It starts even.
        campaign.began = (ahead.level, ahead.xp)
    if scene.treasure is not None and scene.where not in campaign.looted:
        campaign.looted.append(scene.where)
        _haul(campaign, scene, scene.treasure, made, picks)
    if scene.kind != "combat" or made.outcome != "won":
        return
    if not any(s.treasure for s in module.scenes.values()):
        if ahead.level > campaign.parcel_level:
            if campaign.parcel_level:
                campaign.parcels = 0
            campaign.parcel_level = ahead.level
        _parcel(campaign, module, scene, made)
    want = treasure.expected(campaign.began, ahead.level, ahead.xp, len(sheets))
    # A book often keeps its big hoard for the end, and nothing is taken back.
    later = treasure.ahead(module, scene, campaign.visited)
    extra = treasure.catch_up(want - campaign.found - later, ahead.level,
                              len(sheets))
    if extra:
        each = _share(campaign, extra)
        made.say(
            f"Treasure: {extra} gp more, {each} each. The party has found "
            f"{campaign.found - extra:.0f} gp worth and the book has "
            f"{later:.0f} more ahead, where {want:.0f} is expected at level "
            f"{ahead.level}.", "note",
            f"The party finds {extra:,} more gold pieces: {each:,} each.")


def _share(campaign: Campaign, gold: float) -> int:
    """Split gold evenly and keep what will not split. What each one gets."""
    sheets = campaign.party.sheets
    campaign.found += gold
    pot = round(gold + campaign.change, 2)
    each = int(pot // len(sheets))
    campaign.change = round(pot - each * len(sheets), 2)
    for sheet in sheets:
        sheet.coins += each
    return each


def _gold(amount: float) -> str:
    return f"{amount:,.12g}"


def _find(campaign: Campaign, ref: str, level: int, otherwise: int) -> tuple[int, str]:
    """Hand an item to the hero it helps most, or to `otherwise`. Who has it, and
    how the sentence about it ends. The computer's heroes put on what is better;
    a player is told that theirs could. #2156."""
    slot = wear.who_for(campaign.party, ref, level, otherwise)
    return slot, _hold(campaign, slot, ref, level)


def _hold(campaign: Campaign, slot: int, ref: str, level: int) -> str:
    """Give it to this hero. How the sentence about it ends."""
    sheet = campaign.party.sheets[slot]
    wear.pack(sheet, ref, level)
    sheet.finds += 1
    if ref == raising.RITUAL:
        return (", and packs it away. It can bring one dead hero back to life, for "
                f"{raising.price()} gold and a night's work.")
    if ref == cure.RITUAL:
        return (", and packs it away. It can rid one hero of a disease, for "
                f"{cure.price()} gold.")
    if ref == gloss.RITUAL:
        return (", and packs it away. It lets one hero read any one language for a day, "
                f"for {gloss.price()} gold.")
    if not wear.gain(sheet, ref, wear.plus_at(ref, level)):
        return ", and packs it away. It is not in use."
    if campaign.controls(slot) == "human":
        return ", and packs it away. It is better than what they use now."
    wear.put_on(sheet, ref)
    return ", and puts it to use."


def pick(campaign: Campaign, at: int, ref: str, slot: int | None = None) -> Line:
    """A player picks what an open find is, for `slot` or else for whose pick it is.
    The line to show. Raises `ValueError` if it is not on the list. #2216."""
    whose, got = None, None
    if 0 <= at < len(campaign.picks):
        whose = wear.picker(campaign, campaign.picks[at])
        got = next((e for e in wear.pick_list(campaign, at) if e["ref"] == ref), None)
    to = whose if slot is None else slot
    if whose is None or got is None or to not in range(len(campaign.party.sheets)):
        raise ValueError("That is not one of the things to pick from.")
    # It was counted as given when it was found.
    campaign.party.sheets[whose].finds -= 1
    del campaign.picks[at]
    kind = f"{plain.item(ref)} (level {got['level']})"
    return Line(f"Picked: {ref}, level {got['level']}.", "note",
                f"{_who(campaign, to)} takes {kind}"
                f"{_hold(campaign, to, ref, got['level'])}", (Thing(ref, kind, both=True),))


def _nobody_to_pick(campaign: Campaign, made: Step) -> None:
    """A find whose player no longer holds that hero is the game's to choose."""
    for one in [p for p in campaign.picks if wear.picker(campaign, p) is None]:
        campaign.picks.remove(one)
        find = Find(level=one["level"], of=tuple(one["of"]), rarity=one["rarity"])
        got = wear.choose(campaign.party, find, Random(f"{campaign.seed}:{one}"))
        if got is not None:
            slot, use = _find(campaign, *got)
            kind = f"{plain.item(got[0])} (level {got[1]})"
            made.say(f"Left open and picked by the game: {got[0]}.", "note",
                     f"{_who(campaign, slot)} takes {kind}{use}",
                     (Thing(got[0], kind, both=True),))


def _given(campaign: Campaign, ref: str, otherwise: int) -> str:
    """The same, for something a scene hands over: at its lowest level."""
    slot, use = _find(campaign, ref, 0, otherwise)
    return f"{_who(campaign, slot)} is given {plain.item(ref)}{use}"


def _haul(campaign: Campaign, scene: Scene, haul: Haul, made: Step,
          picks: bool = False) -> None:
    """Hand over what the page prints, once per place. With `picks`, a find the page
    leaves open waits for the player whose hero it goes to. #2216."""
    sheets = campaign.party.sheets
    draw = _stream(campaign, scene, "treasure")
    sold = [f for f in haul.finds if f.gp]
    gold = haul.coins + sum(f.gp * f.count for f in sold)
    if gold:
        each = _share(campaign, gold)
        got = [f"{f.what} (worth {_gold(f.gp)} gold"
               + (f", and there are {f.count} of them)" if f.count > 1
                  else ")") for f in sold]
        if haul.coins:
            got.append(f"{_gold(haul.coins)} gold pieces")
        made.say(
            f"Treasure, as printed: {_gold(gold)} gp, {each} each, "
            f"{_gold(campaign.change)} left over.", "note",
            f"The party finds {plain.listed(got)}. "
            + (f"That is {each:,} gold each." if each else
               "It is too little to share out yet, so they keep it together."))
    for f in haul.finds:
        if f.gp:
            continue
        for _ in range(f.count):
            ref = named = treasure.item_named(f.what)
            swapped, rung = f.what and not ref, f.level
            nobodys = min(range(len(sheets)),
                          key=lambda n: (sum(sheets[n].carried.values()), n))
            if not f.what:
                if picks and (slot := wear.whose_pick(campaign, f)) is not None:
                    campaign.picks.append({
                        "name": campaign.persona(slot).name, "level": f.level,
                        "of": list(f.of), "rarity": f.rarity})
                    sheets[slot].finds += 1
                    campaign.found += treasure.market_price(f.level)
                    made.say(
                        f"Treasure, as printed: a level {f.level} item, open.", "note",
                        f"{_who(campaign, slot)} finds something magic, and you may "
                        "pick what it is.")
                    continue
                if got := wear.choose(campaign.party, f, draw):
                    ref, rung, nobodys = got
                elif f.of:
                    made.say(
                        f"Treasure: the page has {' or '.join(f.of)}, level {f.level}, and "
                        "nobody can wear any. Another kind instead.", "note",
                        "What lies here is nothing anybody in the party can use, so it is "
                        "another kind of thing instead.")
            if not ref and f.level:
                ref = treasure.item_for(f.level, draw)
            if not ref:
                made.say(
                    f"Treasure: the page has {f.what!r} and no item matches "
                    "it, so nothing was carried away.", "note",
                    "The party is offered this, but the game has no such "
                    f"item, so nobody carries it: {f.what}.")
                continue
            level, cost = treasure.price(ref, rung)
            # What the page left open counts at the page's level, as it does before
            # it is found and while it waits to be picked.
            campaign.found += cost if named else treasure.market_price(f.level)
            slot, use = _find(campaign, ref, level or f.level, nobodys)
            kind = plain.item(ref) + (f" (level {level})" if level else "")
            made.say(
                f"Treasure, as printed: {ref}, level {level}"
                + (f", in place of {f.what!r}, which is not written"
                   if swapped else "") + ".", "note",
                f"{_who(campaign, slot)} finds {kind}{use}",
                (Thing(ref, kind, both=True),))


def _parcel(campaign: Campaign, module: Module, scene: Scene,
            made: Step) -> None:
    """Hand the party the next monetary parcel. #969.

    No treasure was awarded anywhere -- a party finished a module with
    what `chargen` dealt it and nothing else.

    **One parcel per fight overcome, and six per level, which is where
    the printed distribution falls out rather than being rolled.** The
    page says: *"over the course of eight to ten encounters, use one
    treasure hoard of three parcels, two treasures of two parcels each,
    and three treasures with a single parcel. That leaves two to four
    encounters with no treasure reward."* Six of the ten parcels are
    monetary, so six fights carry money and the rest carry none -- not
    because a die said so, but because the level's treasure is spent.
    That is the same shape the page describes with no roll invented.

    **Ten parcels, not six.** The four item parcels come first -- the page
    lists them as parcels 1 to 4 and they are the dearest -- and the six
    monetary ones follow. So the first four fights of a level hand over an
    item each and the next six hand over coin.

    **Ten for the printed five characters, and the real head count
    otherwise.** DMG page 125 adds a parcel per character above five and
    removes named parcels below it, so a party of four gets nine and a
    party of eight thirteen. `treasure.group_size` is the table and both
    halves read it -- the item parcels through `parcels_for`, the monetary
    ones through `shares`. #1021.

    **An item goes to the hero it helps most**, and `_find` says who puts one
    on. #2156.

    `hoard` starts the count again when the party reaches a new level.
    """
    level = scene.level or module.party_level
    # **The item parcels first**, which is the order the page lists them
    # in and the order DMG2's alternative rewards assume -- they replace
    # "the highest-level magic items you would otherwise give out", which
    # only means anything if parcel 1 is the dearest. #969.
    # **The real head count, not the printed five.** DMG page 125 adds a
    # parcel per character above five and removes named parcels below it,
    # and `len(sheets)` is already what `per_head` and `xp.pay` read --
    # including after `bury` has taken somebody out of the party. #1021.
    found = treasure.parcels_for(
        level, _stream(campaign, scene, "treasure"),
        len(campaign.party.sheets))
    if campaign.parcels < len(found):
        # **The step comes back with the parcel rather than being indexed
        # out of `ITEM_STEPS`.** The returned list is not the printed four
        # in order: a thin level drops its parcel and `#1021`'s group-size
        # adjustment drops and adds named ones, so `parcels - 1` named the
        # wrong step for a party of four and raised for a party of eight.
        ref, is_reward, step = found[campaign.parcels]
        campaign.parcels += 1
        campaign.found += treasure.price(ref, level + step)[1]
        # **To one character, not split.** An item is one object; the coin
        # half divides because coin does. Round-robin by parcel so a
        # four-item level does not load one sheet.
        slot = (campaign.parcels - 1) % len(campaign.party.sheets)
        use = ""
        if not is_reward:
            slot, use = _find(campaign, ref, level + step, slot)
        who = campaign.party.sheets[slot]
        total = len(found) + len(treasure.shares(level, len(campaign.party.sheets)))
        if is_reward:
            # **`rewards`, not `carried`.** A reward is not a physical
            # object, so the noun matters: it takes no slot and nobody
            # holds it. Keyed on the level it arrived at, because it
            # fades five levels later and that is the only thing worth
            # remembering about it. #1020.
            who.rewards[ref] = level
            gift = f"a special gift (level {level + step})"
            made.say(
                f"Treasure: {ref}, a level {level + step} alternative "
                f"reward (parcel {campaign.parcels} of {total}) -- not a "
                "physical object, so it takes no slot and nobody holds "
                f"it. Fades at level {level + treasure.FADES_AFTER}, "
                "which nothing reaches yet (#1013).",
                "note",
                # **No fading said here.** Nothing takes one away again, so
                # promising a player that it goes would be false. #1945.
                f"{_who(campaign, slot)} is given {gift}. It is not "
                "an object, so there is nothing to carry.",
                (Thing(ref, gift, both=True),),
            )
        else:
            kind = f"{plain.item(ref)} (level {level + step})"
            made.say(
                f"Treasure: {ref}, a level {level + step} "
                f"item (parcel {campaign.parcels} of {total}).",
                "note",
                f"{_who(campaign, slot)} finds {kind}{use}",
                (Thing(ref, kind, both=True),),
            )
        return
    purse = treasure.shares(level, len(campaign.party.sheets))
    if not purse:
        made.say(
            f"No treasure can be worked out for level {level} -- no "
            "priced item is written there.",
            "note",
            "The party finds nothing worth taking.",
        )
        return
    spent = campaign.parcels - len(found)
    if spent >= len(purse):
        return
    parcel = purse[spent]
    campaign.parcels += 1
    campaign.found += parcel
    each = treasure.per_head(parcel, len(campaign.party.sheets))
    for sheet in campaign.party.sheets:
        sheet.coins += each
    made.say(
        f"Treasure: {parcel} gp, {each} each "
        f"(parcel {campaign.parcels} of {len(found) + len(purse)} for "
        f"level {level}).",
        "note",
        f"The party finds {parcel:,} gold pieces: {each:,} each.",
    )


def charge(campaign: Campaign, scene: Scene, made: Step) -> None:
    """Charge what losing this scene cost, with the exit unchanged. #975.

    Camille's ruling -- *"skill challenges should never prevent the plot
    from progressing"* -- was honoured, and that was the whole problem: a
    lost challenge progressed **identically** to a won one. `on_failure`
    is a scene id, so a module could branch or say nothing, and the
    imported one does not branch.

    DMG2's answer is the same scene and a worse party:

    > *On either a success or a failure, the characters will move on to the
    > same obstacle. However, on a failure, they move on at a significant
    > disadvantage.*

    **Charged on a loss of any kind of scene**, not on a challenge, which
    is #975's own comment's recommendation: DMG2's taxonomy names *"fewer
    healing surges or daily powers"* for a costly **combat** win and the
    body proposes the same list for a lost challenge, so keying this on
    `Scene.kind` would build it twice.

    A `rest` cost is the one that is not a number: it denies the *next*
    short rest rather than taking something now, which is why it sets a
    flag on the campaign instead of touching a sheet.
    """
    # No `or not scene.cost`: the loop below is empty for a scene
    # that declares none, so the extra test was dead -- a plant that
    # removed it changed nothing, which is how I found out.
    if made.outcome != "lost":
        return
    scored = made.challenge[0] if made.challenge else 0
    for item in scene.cost:
        if not item.due(scored):
            continue
        if item.what in LATER:
            waiting = (campaign.behind if item.what == "failure"
                       else campaign.harder)
            waiting[item.scene] = waiting.get(item.scene, 0) + item.each
            made.say("Lost: this will make a later challenge harder.", "note")
            continue
        if item.what == "rest":
            campaign.denied = True
            made.say(
                "Lost: the party presses on without the chance to catch "
                "their breath -- the next short rest is denied.",
                "note",
                "The party has to press on, and will get nothing from its "
                "next rest.",
            )
            continue
        if item.what.endswith(" power"):
            _lose_powers(campaign, item, made)
            continue
        short: list[tuple[int, int]] = []
        for slot, sheet in enumerate(campaign.party.sheets):
            if item.what == "surge":
                if item.lasting:
                    sheet.withheld[ADVENTURE] = (
                        sheet.withheld.get(ADVENTURE, 0) + item.each)
                have = sheet.surges
                if have is None:
                    continue
                sheet.surges = max(0, have - item.each)
                # What a surge that isn't there costs, as in the cold: the hero's level.
                # A lasting one is paid out of the next day's instead. #2259.
                if not item.lasting and have < item.each and falls_mod.awake(sheet):
                    hurt = sheet.level * (item.each - max(0, have))
                    sheet.hp = (sheet.max_hp if sheet.hp is None else sheet.hp) - hurt
                    short.append((slot, hurt))
            elif item.what == "action point":
                sheet.action_points = max(
                    0, sheet.action_points - item.each)
        made.say(
            f"Lost: {item.each} {item.what}"
            f"{'s' if item.each != 1 else ''} each -- the party moves on "
            "to the same obstacle at a disadvantage.",
            "note",
            f"Losing costs each of the party {_price(item)}.",
        )
        for slot, hurt in short:
            made.say(f"{_who(campaign, slot)} has too few surges and takes {hurt} damage.",
                     "note", f"{_who(campaign, slot)} has no healing surge left to lose, "
                     f"and takes {hurt} damage.")


def learn(campaign: Campaign, scene: Scene, made: Step) -> None:
    """Tell the party what their successes bought, won or lost. #1931.

    **Kept as well as said**, in the record every later scene is answered
    from, or the DM contradicts what the party was just told.
    """
    if made.challenge is None:
        return
    for item in scene.learns:
        if made.challenge[0] < item.at:
            continue
        made.say(item.says, "scene")
        _put_on_record(campaign, scene, item.about, item.says)


def search(campaign: Campaign, scene: Scene, made: Step) -> None:
    """Tell the party what they find when it is over. #1964.

    A miss is not printed, as in `look_round`: it would be a hint. It is on
    `Step.noticing`. Looking uses a board of its own, so it costs nothing.
    """
    if made.outcome == "lost":
        return
    if scene.rite is not None:
        found = scene.rite.after[made.rite]
        made.say(found, "scene")
        _put_on_record(campaign, scene, scene.rite.about, found)
    if not scene.finds:
        return
    table = None
    totals: dict[tuple[int, str], int] = {}
    for item in scene.finds:
        held = campaign.told.find(item.about)
        if held and item.says in [f.text for f in held.facts]:
            continue
        saw: list[str] = []
        if item.skill:
            table = table or table_mod.lay(
                campaign.party, seed=seed_for(campaign, scene, "search"))
            for slot, sheet in enumerate(campaign.party.sheets):
                key = (slot, item.skill)
                if key not in totals:
                    totals[key] = table.check(slot, item.skill, item.dc).total
                made.noticing.append((*key, item.dc, totals[key]))
                if totals[key] >= item.dc:
                    saw.append(campaign.persona(slot).name or sheet.cls.title())
            if not saw:
                continue
            made.say(f"  {item.skill.title()} DC {item.dc}: {', '.join(saw)}",
                     "roll", f"  Found by {', '.join(saw)}:")
        made.say(item.says, "scene")
        _put_on_record(campaign, scene, item.about, item.says,
                       told_by=tuple(saw))
        _in_words(campaign, scene, made, item)


def _in_words(campaign: Campaign, scene: Scene, step: Step,
              item: Notice | Found, slots: list[int] | None = None) -> None:
    """Tell the player what the words mean, or that nobody knows them. #2176.

    `slots` is who came near enough to try; without it, everybody who is up. What
    they mean goes on record only once somebody has read it, so nobody the DM plays
    knows it before.
    """
    if (tongue := item.tongue) is None:
        return
    who = [campaign.persona(slot).name or sheet.cls.title()
           for slot, sheet in enumerate(campaign.party.sheets)
           if (slots is None or slot in slots) and not (sheet.hp is not None and sheet.hp <= 0)
           and (tongue.language in sheet.speaks
                or gloss.understands(campaign, slot, tongue.language))]
    if who:
        step.say(f"  {', '.join(who)} {'know' if len(who) > 1 else 'knows'} "
                 f"{tongue.language.title()}:", "roll")
        step.say(tongue.means, "scene")
        told = tongue.means
    else:
        told = ("The words are in a language nobody in the party knows." if slots is None
                else "Nobody who noticed knows the language.")
        step.say(told, "scene")
    if item.about:
        _put_on_record(campaign, scene, item.about, told, told_by=tuple(who))


def _unfound(campaign: Campaign, module: Module) -> set[tuple[str, str]]:
    """Every secret door the party has not found: its room, where it goes."""
    out = set()
    for scene in module.scenes.values():
        for item in scene.finds:
            held = campaign.told.find(item.about) if item.opens else None
            if item.opens and not (
                    held and item.says in [f.text for f in held.facts]):
                out.add((scene.id, item.opens))
    return out


def _put_on_record(campaign: Campaign, scene: Scene, about: str, says: str,
                   *, told_by: tuple[str, ...] = ()) -> None:
    """Put something the party found out on record, once."""
    held = campaign.told.find(about)
    if held is None or says not in [f.text for f in held.facts]:
        campaign.told.remember(about, says, where=scene.id, kind="thing",
                               source="earned", told_by=told_by)


def stake(scene: Scene, made: Step) -> None:
    """Say what losing will cost, **before** it is played. #975.

    DMG2's framing advice is to *"build tension by showing players the
    negative consequences of failure"*. A cost discovered afterwards is a
    punishment; one stated beforehand is a stake, and that is the whole
    difference between the two.
    """
    if any(c.tiered and not c.says for c in scene.cost):
        made.say("Losing this will cost the party, and the worse it goes the "
                 "more it will cost.", "note")
    for item in scene.cost:
        if item.says:
            made.say(item.says, "note")
        elif item.tiered:
            continue
        elif item.what in LATER:
            made.say("Losing this will make a later challenge harder.", "note")
        elif item.what == "rest":
            # Not per character, so not "1 rest(s) each" -- a denied rest
            # is one thing the party loses together.
            made.say("Losing this will cost the party their next rest.",
                     "note")
        else:
            made.say(
                f"Losing this will cost {item.each} {item.what}"
                f"{'s' if item.each != 1 else ''} each.",
                "note",
                f"Losing this will cost each of the party {_price(item)}.",
            )


class Says(Protocol):
    """What `rally` needs of a step: somewhere to put a line.

    **A protocol rather than `Step`**, because that is the honest
    signature: this pass reads nothing off a step and only reports. Typing
    it as `Step` made `drivers.rally` pass a recorder that `ty` then
    refused -- 27 diagnostics above the baseline, every one in the driver
    rather than here. Narrowing the requirement to what the code uses
    fixes the driver without loosening anything. #1075.
    """

    def say(self, text: str, kind: str = ...) -> None: ...


def rally(world: World, step: Says) -> None:
    """Once the fighting stops, the standing try to save the dying. #1075.

    Camille's design, on `#1023`:

    > *"after enemies are neutralized, all remaining allies should
    > automatically attempt to stabilize their downed friends. In the event
    > of multiple downed allies, the one closest to death should be
    > stabilized first."*

    and, on what closest to death means:

    > *"Closest to death is by number of failures."*

    **Automatic, because nobody is choosing anything.** The in-combat
    action (`#1074`) is something a character decides to spend a standard
    on while there is still a fight to lose. Here the enemies are down, so
    there is no reason any standing character would *not* try, and no
    decision for a policy to make. That is why this is a campaign-layer
    pass in the shape of `weather` and `travel` rather than a doctrine
    term.

    **Before `harvest`, not after**, which corrects what `#1075` proposed.
    The issue said after `harvest` and before `bury`; the check needs the
    **board** -- real Heal modifiers off a live `Skills` component -- and
    `harvest` is what ends the board's authority. So this runs on the live
    world and `harvest` then carries `Condition.STABLE` onto the sheet,
    where `Sheet.stable` keeps it for the next fight.

    Still before `bury`, which is the half of the issue's ordering that was
    right and is the one that matters: `bury` drops the dead, and a
    character who could have been stabilised must get the chance before
    anybody is removed.

    One attempt per standing character, which is Camille's bound. Not one
    per dying character and not a loop until it works -- a failed check
    means they are still dying, which `#1023` now models honestly.
    """
    from combat_engine.engine import Ident, Side, Team
    from combat_engine.engine.actions import STABILISE_DC
    from combat_engine.engine.components import Condition, Health
    from combat_engine.engine.durations import When
    from combat_engine.engine.query import alive
    from combat_engine.engine.skills import check as roll_check

    mine = [
        eid for eid, side in world.each(Side)
        if side.team == Team.PC
        and (ident := world.get(eid, Ident)) is not None
        and ident.ref.startswith("c:")
    ]
    # **Dying is read off the hit points, not off the condition, and that
    # is the whole reason this pass works.** #1076: the fight's own
    # teardown ends every encounter-duration effect --
    # `Encounter.advance -> finish -> effects.end_encounter`, reason
    # "encounter over" -- and `DYING` is carried by one of them. So by the
    # time anything post-fight runs, a character at -10 has **no
    # conditions at all** and asking `is_(DYING)` answers False. The first
    # version of this asked exactly that and helped nobody, with every
    # assertion green, because the probes called `rally` on a board whose
    # encounter had not finished.
    #
    # The hit points are the truth that survives: `restore_hp` and
    # `_drop` both decide dying by the same two bounds, and `harvest`
    # carries the total onto the sheet. The condition is the in-combat
    # representation of a fact, and this runs after combat.
    #
    # `STABLE` is read the same way for the same reason -- it is also an
    # encounter effect -- so within one `rally` nobody is helped twice,
    # and across fights `Sheet.stable` is what carries it.
    helped: set[int] = set()

    def is_dying(eid: int) -> bool:
        health = world.get(eid, Health)
        if health is None:
            return False
        return health.dying_at < health.hp <= 0

    down = sorted(
        (e for e in mine if is_dying(e) and e not in helped),
        key=lambda e: (-(world.need(e, Health).failures), e),
    )
    if not down:
        return
    standing = [e for e in mine if alive(world, e) and not is_dying(e)]
    if not standing:
        step.say(
            f"{len(down)} dying and nobody standing to help them.", "note")
        return
    for helper, hurt in zip(standing, down, strict=False):
        got = roll_check(world, helper, "heal", STABILISE_DC)
        if got.success:
            world.effects.apply(
                hurt, helper, When.ENCOUNTER, label="stabilised",
                conditions=(Condition.STABLE,),
            )
            helped.add(hurt)
            step.say(Line(
                f"When the fighting stops, {_named(world, helper)} stabilises "
                f"{_named(world, hurt)} ({got.total} vs {STABILISE_DC}).",
                "note",
                f"When the fighting stops, the {_named(world, helper)} stops the "
                f"{_named(world, hurt)} from dying.",
            ), "note")
        else:
            step.say(Line(
                f"When the fighting stops, {_named(world, helper)} cannot stabilise "
                f"{_named(world, hurt)} ({got.total} vs {STABILISE_DC}) -- "
                f"still dying.",
                "note",
                f"When the fighting stops, the {_named(world, helper)} tries to help "
                f"the {_named(world, hurt)}, who is still dying.",
            ), "note")
    if len(down) > len(standing):
        # Printed rather than silent: a party of two standing and three
        # dying leaves somebody untried, and a clamp this engine does not
        # announce is the fault its own rules file opens by naming.
        step.say(
            f"{len(down) - len(standing)} more dying than there were hands "
            f"to help, so not everybody was tried.", "note")


def _named(world: World, eid: int) -> str:
    """What to call a character in a note. Its class, which is its name."""
    from combat_engine.engine import Ident

    ident = world.get(eid, Ident)
    ref = str(ident.ref) if ident is not None else ""
    return ref.removeprefix("c:").replace("-", " ") or f"e{eid}"


def travel(campaign: Campaign, module: Module, scene: Scene,
           made: Step) -> None:
    """How far the party got, for a scene that says it travelled. #937.

    A journey had no representation at all -- Camille, playing: *"no
    prose for the journey"*. This is the arithmetic half: the party's
    pace, the hours, the going, and the distance those come to.

    **The pace is read off a laid board, not off the sheets.** A
    character's speed is their race's minus their armour, and `Sheet`
    carries no armour -- so re-deriving it here would silently drop the
    term the page itself names as the reason groups are slow.
    `journey.pace` takes the board for that reason.

    **The board is laid and never struck**, which is the difference
    between this and `weather`. `Table.strike` harvests board state back
    onto every sheet, and this reads a speed and changes nothing, so
    harvesting could only write back something no scene did -- the fault
    that once left four characters walking out of a conversation having
    spent ten powers between them.

    Says nothing for a scene that declares no `going`, which is every
    scene in every module today.
    """
    if not scene.going:
        return
    hours = scene.hours or journey.DAY_HOURS
    board = table_mod.lay(
        campaign.party, seed=seed_for(campaign, scene, "travel"))
    speed = journey.pace(board)
    if not speed:
        # Nobody standing, so no pace could be worked out. Said rather
        # than defaulted: a distance off a guessed pace is a number
        # nobody can check.
        made.say("Travel: nobody could be laid out, so no pace", "note",
                 "Nobody is fit to travel.")
        return
    far = journey.miles(speed, hours, scene.going)
    made.say(
        f"Travel: {hours}h at the slowest pace of {speed} over "
        f"{scene.going} going -- {far:g} miles",
        "note",
        f"The party travels {far:g} miles in {plain.some(hours, 'hour')}.",
    )
    owed = journey.overlong(hours)
    if not owed:
        return
    # A board of their own, struck before anybody pays: see `weather`.
    marching = table_mod.lay(campaign.party, seed=seed_for(campaign, scene, "march"))
    try:
        tired = [(slot, target) for target in owed
                 for slot in range(len(campaign.party.sheets))
                 if not marching.check(slot, "endurance", target, purpose="march")]
    finally:
        marching.strike()
    made.say(f"Beyond {journey.DAY_HOURS}h: {len(owed)} Endurance check(s) each, "
             f"DC {owed[0]} to {owed[-1]}.", "note",
             "That is more than a day's march, and it wears everybody down.")
    for slot, target in tired:
        sheet = campaign.party.sheets[slot]
        if (sheet.surges or 0) > 0:
            sheet.surges = (sheet.surges or 0) - 1
            made.say(f"{sheet.cls} fails Endurance {target} on the march and spends a "
                     "healing surge.", "note",
                     f"{_who(campaign, slot)} is worn out by the march, and loses a "
                     "healing surge.")
            continue
        sheet.hp = (sheet.max_hp if sheet.hp is None else sheet.hp) - sheet.level
        made.say(f"{sheet.cls} fails Endurance {target} on the march with no surges left "
                 f"and takes {sheet.level} damage.", "note",
                 f"{_who(campaign, slot)} has no healing surges left, and the march does "
                 f"{sheet.level} damage.")


def _out_of_the_cold(campaign: Campaign, scene: Scene, made: Step) -> None:
    """Give back surges owed to a danger this scene is not in. #971.

    The printed withholding is **conditional on still being there**:

    > *"If a character takes an extended rest **while in an area of
    > environmental danger**, he recovers healing surges lost in combat but
    > not those lost from failed endurance checks."*

    So a party that walks out of the cold and sleeps somewhere warm gets
    them back, and `Sheet.withheld` has to be cleared for the dangers the
    new scene does not name. Without this the first cold night would cost
    surges for the rest of the campaign, which is worse than the bug this
    whole change fixes.

    **A reading, not a quotation.** The page says plainly when the surges
    are *withheld* and does not say in so many words when they return; the
    conditional *"while in an area of"* is the whole of the argument, and
    the deprivation paragraph three paragraphs down states the same shape
    explicitly -- *"cannot regain ... until he eats a meal, drinks, or gains
    access to air again"*. Said here so the next reader knows which half is
    printed.

    **Called before the rest, not after.** `run` charges `weather` at the
    end of the scene, so a cold night's own failures are recorded after this
    has run and are correctly still owed in the morning.
    """
    # **Both kinds of debt, and `without` is why this is a union.** A
    # deprivation is relieved by eating rather than by walking out of
    # somewhere, but the question this asks is the same one either way:
    # does the scene still name the thing that took the surge? Leaving
    # `without` out of the set would have refunded a starving party's
    # surges at the first night it slept while still starving, which is
    # the exact sentence the page refuses -- *"cannot regain healing
    # surges lost to starvation, thirst, or suffocation until he eats a
    # meal, drinks, or gains access to air again"*.
    here = set(scene.exposure) | set(scene.without)
    if poor_night(campaign, scene):
        here.add(POOR_SLEEP)
    for slot, sheet in enumerate(campaign.party.sheets):
        gone = [d for d in sheet.withheld if d not in here and d != ADVENTURE]
        for danger in gone:
            del sheet.withheld[danger]
        if gone:
            made.say(
                f"{sheet.cls} is out of {', '.join(sorted(gone))} and the "
                "surges it cost come back with this rest.",
                "note",
                f"{_who(campaign, slot)} gets back the strength lost to "
                + plain.listed([_hardship(d) for d in sorted(gone)]) + ".",
            )


#: What a deprivation is called on the page, by what a module declares.
#:
#: A module says `without: [food]` because that is the thing the party has
#: none of; the printed rows say *"to resist the effects of starvation,
#: thirst, or suffocation"*. A bonus has to gate on the page's word, so the
#: two vocabularies are mapped here rather than conflated -- and
#: `suffocation` is in the values without being in the keys, because the
#: in-fight rule already uses that purpose (`#1115`) and this is the table
#: that shows the three are one printed sentence. #971.
PURPOSE_OF = {
    "food": "starvation",
    "water": "thirst",
}


def _grace_doubled_for(sheet: Any) -> frozenset[str]:
    """The deprivation purposes this sheet's character survives twice of.

    A thin wrapper so the loop below reads as one question, and so the
    `chargen` import stays function-local the way every other one in this
    module is. Empty for every character but the one race that prints it,
    which is what keeps the arithmetic unchanged by default. `#1140`.
    """
    from combat_engine.chargen import grace_doubled

    try:
        return grace_doubled(sheet.character)
    except Exception:
        # A sheet whose character cannot be rebuilt is not a character with
        # a doubled grace -- the honest direction, and the same one
        # `chargen.proficiency` takes for a ref it cannot resolve.
        return frozenset()


def _checks_due(hours: int, grace_days: int) -> int:
    """How many deprivation checks have fallen due after `hours` of it.

    > *"At the end of the time period (three weeks, three days, or three
    > minutes), the character must succeed on a DC 20 Endurance check.
    > Success buys the character another day (if hungry or thirsty) [...]
    > Then the check is repeated at DC 25, then at DC 30, and so on."*

    So the first check is **at** the end of the grace period and each later
    one buys exactly a day. Lifted out of `deprive` so it can be asserted
    on its own, because every off-by-one available here is silent: a
    `>` for a `>=` loses the first check entirely, and dropping the `+ 1`
    charges a three-day thirst nothing at all.

    Pure arithmetic on hours, so a party that marches eight hours at a time
    crosses a day boundary the same way one that marches for a day does.
    """
    grace = grace_days * 24
    if hours < grace:
        return 0
    return (hours - grace) // 24 + 1


def deprive(campaign: Campaign, module: Module, scene: Scene,
            made: Step) -> None:
    """Charge the rule of three for food and water. #971.

    The other half of `#971`, and `weather`'s docstring deferred it here
    saying it needed *"a surge pool that remembers why a surge went"*
    because *"`Sheet.surges` is a single integer that cannot say that"*.
    That was true when written and `Sheet.withheld` -- a dict keyed by
    cause -- has since answered it, so the stated blocker was already gone.

    > *"When deprived of food, water, or air, the rule of three applies.
    > An adventurer can handle three weeks without food, three days
    > without water, and three minutes without air outside of strenuous
    > situations. [...] At the end of the time period, the character must
    > succeed on a DC 20 Endurance check. Success buys the character
    > another day [...] Then the check is repeated at DC 25, then at DC
    > 30, and so on. When a character fails the check, he loses one
    > healing surge and must continue to make checks. A character without
    > healing surges who fails a check takes damage equal to his level."*

    Four things the page decides and this follows:

    * **The DC does not stop at 30.** *"And so on"*, so it is
      `DEPRIVATION_DC + DEPRIVATION_STEP * n` with no ceiling. `#971`'s
      own comment quoted this as *"the escalating DC 20/25/30"*, which
      would cap a month of starvation at a number a paragon character
      cannot fail.
    * **The ladder is per deprivation, not per scene.** The check after a
      twenty-day march is the twentieth, so the clock lives on the
      campaign and the DC is read off it. Resetting per scene would make
      a long journey cut into chapters strictly easier than the same
      journey in one scene.
    * **A failure does not end it** -- *"loses one healing surge and must
      continue to make checks"*. So every due check is rolled, not just
      up to the first failure.
    * **No surges left is damage equal to level**, which is the same
      consequence `weather` already pays.

    **Not air.** Three minutes is rounds and is the in-fight rule
    (`engine.suffocation`, `#1115`); `module` refuses the word with that
    reason rather than as a spelling mistake.

    **The clock is reset by a scene that does not name the cause**, which
    is the party eating or drinking. That is a reading and not a
    quotation: the page says when a deprivation *starts* costing and when
    the surges *may* return, and says nothing about a partial meal. The
    debt itself is relieved separately by `_out_of_the_cold`, so eating
    makes the surges eligible and the next extended rest hands them back
    -- which is the order the two printed sentences are in.
    """
    # **Reset before charging, and for anything not named.** A scene that
    # does not mention thirst is one where the party drank, so the clock
    # goes back to nought -- otherwise a fed interlude between two marches
    # leaves the second march starting mid-ladder, and a party that ate
    # last week rolls against DC 45.
    for cause in list(campaign.without):
        if cause not in scene.without:
            del campaign.without[cause]
    if not scene.without or scene.hours <= 0:
        return

    # Collect, strike, then spend -- the same ordering `weather` records,
    # and for the same reason: `Table.strike` harvests the board's
    # `Health.surges` onto every sheet, so a surge subtracted while the
    # board was live is overwritten by a board that never knew about it.
    failures: list[tuple[int, str, int]] = []
    #: cause -> every DC rolled against it this scene, in order.
    ladder: dict[str, list[int]] = {}
    rolled = 0
    board = table_mod.lay(campaign.party,
                          seed=seed_for(campaign, scene, "deprivation"))
    try:
        for cause in scene.without:
            grace = DEPRIVATIONS[cause]
            had = campaign.without.get(cause, 0)
            now = had + scene.hours
            campaign.without[cause] = now
            before, after_ = _checks_due(had, grace), _checks_due(now, grace)
            if after_ <= before:
                continue
            for nth in range(before, after_):
                target = DEPRIVATION_DC + DEPRIVATION_STEP * nth
                ladder.setdefault(cause, []).append(target)
                for slot in range(len(campaign.party.sheets)):
                    # **A character may survive twice as long, and that is
                    # the GRACE and not the clock.** `#1140`. The card is
                    # *"you can survive for twice the normal time period
                    # before **you** are required to make such checks"* --
                    # a statement about when this character must check, not
                    # about the party's clock, which `#971` keeps shared
                    # for a reason its own field records: the party goes
                    # thirsty together and started at the same moment.
                    #
                    # So `campaign.without`, the DC ladder and `before`/
                    # `after_` above are all untouched. What differs per
                    # character is how many of those checks have fallen due
                    # *for them*, which is `_checks_due` asked again with a
                    # doubled grace. A character the clock has not caught
                    # up with yet simply does not roll.
                    #
                    # Declared by the row, read by `chargen`, so `story/`
                    # never names a trait ref -- the layering `#1140`'s own
                    # note argued for.
                    mine = grace
                    sheet = campaign.party.sheets[slot]
                    if PURPOSE_OF[cause] in _grace_doubled_for(sheet):
                        mine = grace * 2
                        if _checks_due(now, mine) <= nth:
                            continue
                    rolled += 1
                    # **The purpose is the page's word, not the field's.**
                    # A row prints *"to resist the effects of starvation,
                    # thirst, or suffocation"*, so a bonus gates on
                    # `starvation` -- `food` is what a module declares and
                    # nothing printed says it.
                    if not board.check(slot, "endurance", target,
                                       purpose=PURPOSE_OF[cause]):
                        failures.append((slot, cause, target))
    finally:
        board.strike()

    # **Printed whether or not anything fell due**, because "the party
    # marched three days thirsty and nothing happened" and "the clock is
    # not running" read identically otherwise, and one of them is a bug.
    for cause in scene.without:
        total = campaign.without.get(cause, 0)
        grace = DEPRIVATIONS[cause]
        if _checks_due(total, grace) <= 0:
            made.say(
                f"{total}h without {cause}: inside the {grace}-day grace "
                "the rule of three allows, so no Endurance check falls due.",
                "note",
                f"The party has gone {plain.some(total, 'hour')} without "
                f"{cause}. Nobody is worse for it yet.",
            )
    # **The DCs as rolled, collected in the loop rather than recomputed.**
    # The first version of this note re-derived the ladder afterwards from
    # `scene.without[0]`, so a scene naming both food and water printed
    # water's DCs against both and a reader checking the escalation would
    # have been checking the wrong cause. Recomputing what a loop already
    # knew is how that happened.
    if ladder:
        made.say(
            f"{rolled} Endurance check(s) against going without "
            + "; ".join(
                f"{cause} at DC {', '.join(str(d) for d in dcs)}"
                for cause, dcs in ladder.items()
            ) + ".",
            "note",
            f"Going without {plain.listed(list(ladder))} is wearing the party "
            "down.",
        )
    for slot, cause, target in failures:
        sheet = campaign.party.sheets[slot]
        left = sheet.surges or 0
        if left > 0:
            sheet.surges = left - 1
            sheet.withheld[cause] = sheet.withheld.get(cause, 0) + 1
            made.say(
                f"{sheet.cls} fails Endurance {target} against going "
                f"without {cause} and spends a healing surge.",
                "note",
                f"{_who(campaign, slot)} is weakened by {_hardship(cause)}, "
                "and loses a healing surge.",
            )
        else:
            hurt = sheet.level
            sheet.hp = (sheet.max_hp if sheet.hp is None else sheet.hp) - hurt
            made.say(
                f"{sheet.cls} fails Endurance {target} against going "
                f"without {cause} with no surges left and takes {hurt} "
                "damage.",
                "note",
                f"{_who(campaign, slot)} has no healing surges left, "
                f"and {_hardship(cause)} does {hurt} damage.",
            )


def weather(campaign: Campaign, module: Module, scene: Scene,
            made: Step) -> None:
    """Spend the party's surges on the hours they stood in the cold. #971.

    **A healing surge could only be lost to a fight**, and the printed rules
    have another way to spend one. Six content rows across six files already
    say so in their own docstrings -- a racial trait that is wholly inert, a
    level-4 daily with an empty body, a marked item power, and two monster
    traits that note there is no rule for them to switch off.

    > *Every eight hours within an area of environmental danger, the
    > character must succeed on an Endurance check. Each time a character
    > fails, he loses one healing surge. If a character has no healing
    > surges left when he fails a check, he loses hit points equal to his
    > level.*

    Three things the printed text decides and this follows:

    * **One check per danger**, not one per scene: *"if two or more
      environmental dangers apply at the same time (such as climbing a
      mountain in a snowstorm), characters make Endurance checks against
      each danger."*
    * **A check every eight hours**, so the hours are what the module
      states and the number of checks falls out of them.
    * **+2 while sheltered**, because an extended rest is *"resting and not
      exerting himself"* -- which makes a cold night cheaper than a cold
      day's march, and is the only reason the rest kind is consulted here.

    **Not deprivation** -- that is `deprive`, below, and this paragraph
    used to say it was *"left there"* for a reason that had already been
    answered. It read:

        it needs a surge pool that remembers *why* a surge went [...] and
        `Sheet.surges` is a single integer that cannot say that

    True when written, and `Sheet.withheld` -- a dict keyed by cause, built
    for *this* function's own debt -- answers it exactly. So the stated
    blocker was removed by the change that wrote this docstring, and the
    docstring went on naming it. The rule of three is charged by `deprive`
    on a different clock: a grace period in days rather than a check every
    eight hours, and relieved by eating rather than by walking out.
    """
    if not scene.exposure or scene.hours <= 0:
        return
    spells = scene.hours // EXPOSURE_HOURS
    if spells <= 0:
        made.say(
            f"{scene.hours}h of {', '.join(scene.exposure)}: under "
            f"{EXPOSURE_HOURS}h, so no Endurance check falls due.",
            "note",
            "The party is not out in the "
            f"{plain.listed(list(scene.exposure))} for long enough to be hurt "
            "by it.",
        )
        return
    eased = SHELTERED if scene.kind == "rest" else 0

    # **Rolled on the board, applied after it is struck.** `Table.strike`
    # calls `harvest`, which writes the board's `Health.surges` back onto
    # every sheet -- so a surge subtracted while the board was live would be
    # overwritten by the board that never knew about it. Collect, strike,
    # then spend. Finding that out first saved a silent no-op.
    failures: list[tuple[int, str, int]] = []
    board = table_mod.lay(campaign.party, seed=seed_for(campaign, scene, "cold"))
    try:
        for danger in scene.exposure:
            target = DANGERS[danger] - eased
            for _ in range(spells):
                for slot in range(len(campaign.party.sheets)):
                    # The danger's own name, so a row printing a bonus
                    # against the cold has something to gate on. Safe to
                    # add: nothing reads these words today -- the only
                    # three purposes in the tree are `swim`,
                    # `suffocation` and `trap` -- so no row's behaviour
                    # moves, and the hook is there when one wants it.
                    if not board.check(slot, "endurance", target,
                                       purpose=danger):
                        failures.append((slot, danger, target))
    finally:
        board.strike()

    # **The total, not the per-danger count.** One check every eight hours
    # *against each danger*, so a party on a mountain in a snowstorm rolls
    # twice as often as one on a still mountain -- and stating the product
    # is what makes that observable. A note saying only `spells` passed a
    # plant that rolled against the first danger and ignored the rest.
    told = (f"{scene.hours}h of {', '.join(scene.exposure)}: "
            f"{spells * len(scene.exposure)} Endurance check(s) each")
    made.say(told + (f", +{eased} while sheltered." if eased else "."), "note",
             f"The party spends {plain.some(scene.hours, 'hour')} in the "
             f"{plain.listed(list(scene.exposure))}"
             + (", with some shelter." if eased else "."))
    for slot, danger, target in failures:
        sheet = campaign.party.sheets[slot]
        left = sheet.surges or 0
        if left > 0:
            sheet.surges = left - 1
            # **Recorded as owed, not merely spent.** *"he recovers healing
            # surges lost in combat but not those lost from failed endurance
            # checks"* -- so `Party.rest(extended=True)` has to know this one
            # was an Endurance failure rather than a fight, and
            # `Sheet.withheld` is where it looks. Without this the night's
            # rest gave every one of them back and the whole cost this
            # function charges was refunded.
            sheet.withheld[danger] = sheet.withheld.get(danger, 0) + 1
            made.say(
                f"{sheet.cls} fails Endurance {target} against {danger} "
                "and spends a healing surge.",
                "note",
                f"{_who(campaign, slot)} is weakened by the {danger}, and "
                "loses a healing surge.",
            )
        else:
            # Damage equal to level, which is the printed consequence of
            # having nothing left to spend.
            hurt = sheet.level
            sheet.hp = (sheet.max_hp if sheet.hp is None else sheet.hp) - hurt
            made.say(
                f"{sheet.cls} fails Endurance {target} against {danger} "
                f"with no surges left and takes {hurt} damage.",
                "note",
                f"{_who(campaign, slot)} has no healing surges left, "
                f"and the {danger} does {hurt} damage.",
            )


def rested_since_the_last_fight(campaign: Campaign, module: Module) -> bool:
    """Has the party had a rest since their last fight? #947.

    Walks back through `visited` and answers on whichever comes first: a
    rest means yes, a fight means no. Neither means this is their first
    fight and they arrived fresh.

    **Short or extended, both count.** The sidebar's phrase is *"the
    benefit of a short rest"* and an extended rest is strictly more, so
    distinguishing them here would make a night's sleep count for less
    than five minutes.

    Needs no new bookkeeping, which is what the issue noticed: `visited`
    already holds the sequence and the module already knows each kind.
    """
    for kind, _night in _back(campaign, module):
        if kind == "rest":
            return True
        if kind == "combat":
            return False
    return True


def _already_rested(campaign: Campaign, module: Module) -> bool:
    """Has an extended rest happened with nothing since? #993.

    An extended rest is **once per day** with a printed lockout -- *"After
    you finish an extended rest, you have to wait 12 hours before you can
    begin another one"* -- and nothing bounded it, so a campaign of three
    consecutive rest scenes took all three in silence.

    **Scenes, not hours.** `Campaign.clock` counts scenes played and rests
    taken and is deliberately not a real clock (#965), so the literal
    twelve hours cannot be expressed. This is the coarser rule the issue
    proposed instead: a second extended rest waits until *something has
    happened*. It catches the only shape a module is likely to produce and
    it is what keeps the milestone counter from being reset at will.

    **A short rest does not unlock one**, which is why this walks past a
    `rest` scene rather than stopping at it: a short rest is five minutes
    and the lockout is twelve hours, so a party cannot launder an extended
    rest through one.

    Derived from `visited` rather than counted into a field. There is
    exactly one source of truth that way, and the alternative -- a
    `since_rest` counter -- is another number to keep in step with the
    thing it describes.
    """
    for kind, night in _back(campaign, module):
        if kind != "rest":
            return False
        if night:
            return True
    return False


def morning(campaign: Campaign, module: Module) -> bool:
    """Is it the morning after a night's sleep that did them good?

    From the night until the next scene, which is when a hero may change what is ready.
    **A night a lost scene cost them is not one**: they slept, and got nothing from it.
    """
    return campaign.woke_fresh and _already_rested(campaign, module)


def _back(campaign: Campaign, module: Module) -> Iterator[tuple[str, bool]]:
    """Each scene's kind and each rest, newest first, and was it a night."""
    # 2 is a fight the party ran from, which `visited` does not have. #2245.
    camps = list(campaign.camps)
    for n in range(len(campaign.visited), -1, -1):
        while camps and camps[-1][0] >= n:
            what = camps.pop()[1]
            yield "combat" if what == 2 else "rest", what == 1
        scene = module.scenes.get(campaign.visited[n - 1]) if n else None
        if scene is not None:
            yield scene.kind, scene.kind == "rest" and scene.extended


#: At this many healing surges or fewer a hero needs a night. #2028.
WORN_AT = 2


def worn_out(campaign: Campaign) -> int:
    """How many heroes only a night's sleep will put right.

    Hit points are not counted: a hero with surges heals in five minutes, and
    one with none is counted here already.
    """
    return sum(s.surges is not None and s.surges <= WORN_AT
               and s.surges < s.max_surges and not s.down
               for s in campaign.party.sheets)


#: What the DM is told when a player asks to stop. **Settled before it writes**,
#: or it describes a night that never happens. Orders, not facts, so neither
#: can be read out as it stands. #1981.
REST_YES = {
    "night": "THE PARTY ASKED TO SLEEP HERE, and it will, once this talk is"
             " over. Have somebody agree to it in a few words. Do not write"
             " the night itself, and do not say that anybody has slept.",
    "short": "THE PARTY ASKED TO STOP AND REST, and it will, for five minutes,"
             " once this talk is over. Have somebody agree to it in a few"
             " words. Do not write the rest itself.",
}
#: Asked whether they could, which is not saying that they will.
REST_MAY = {
    "night": "THE PARTY ASKED WHETHER THEY COULD SLEEP HERE. They can. Have"
             " somebody say so in a few words and ask if they want to. Nobody"
             " sleeps or makes camp in what you write.",
    "short": "THE PARTY ASKED WHETHER THEY COULD REST HERE. They can, for five"
             " minutes. Have somebody say so in a few words and ask if they"
             " want to. Nobody rests in what you write.",
}
#: **And the players are told by the game**, as they are when it is refused. Left
#: to a 7B, half of those who asked were never answered. #2028.
REST_SAYS = {
    ("may", "night"): "You could sleep here, if you want to.",
    ("may", "short"): "You could stop here for five minutes, if you want to.",
    ("yes", "night"): "You will sleep here once this talk is over.",
    ("yes", "short"): "You will take a short rest once this talk is over.",
}
_TAKES_IT = re.compile(
    r"\W*(?:yes|yeah|aye|sure|okay|ok|please|let['\u2019]s do (?:it|that))\b", re.I)
REST_NO = ("THE PARTY ASKED TO REST, and it cannot. Nobody rests, sleeps or"
           " makes camp in what you write. Have somebody tell them why:\n  ")


def _hears_rest(campaign: Campaign, module: Module, scene: Scene,
                step: Step) -> Callable[[str], str]:
    """Answers a player's line that asks to rest, for the DM to put in words.

    **"Can we rest here?" is told whether they may, and nobody lies down.** The
    next line can take it up with a yes.
    """
    offered = ""

    def heard(line: str) -> str:
        nonlocal offered
        was, offered = offered, ""
        asked = asks_to_rest(line)
        took = not asked and was and _TAKES_IT.match(line)
        asked = asked or (was if took else "")
        # A scene that is a rest already is one: they are at camp.
        if not asked or scene.kind == "rest":
            return ""
        why = why_not_rest(campaign, module, night=asked == "night", here=scene)
        if why:
            step.say(f"No {asked} rest: {why}", "note", why)
            return REST_NO + why
        if asked == "night" and (why := _warning(campaign, module, scene)):
            offered = asked
            step.say("Asked about a night rest: warned.", "note", why)
            return REST_MAY[asked]
        if not took and all(
                part.rstrip(" \"'\u201d\u2019").endswith("?")
                for part in re.findall(r"[^.?!]+[.?!]*[\"'\u201d\u2019]*", line)
                if asks_to_rest(part)):
            offered = asked
            step.say(f"Asked about a {asked} rest: allowed.", "note",
                     REST_SAYS["may", asked])
            return REST_MAY[asked]
        campaign.wants_rest = asked
        step.say(f"A {asked} rest once this scene is over.", "note",
                 REST_SAYS["yes", asked])
        return REST_YES[asked]
    return heard


def _cleared(campaign: Campaign, here: Scene) -> bool:
    """Are the fights won that make it safe to sleep here?"""
    return bool(here.night_after) and set(here.night_after) <= set(campaign.won)


def poor_night(campaign: Campaign, here: Scene) -> int:
    """Surges a night here costs the day after, where the page says so. #2029."""
    return 0 if _cleared(campaign, here) else here.night_costs


def _warning(campaign: Campaign, module: Module, here: Scene) -> str:
    """The warning due before a bad night, and it is then given. Once a place."""
    late = _too_late(campaign, module, more=1)
    key = here.id + ("!" if late else "")
    if not (late or poor_night(campaign, here)) or campaign.uneasy == key:
        return ""
    campaign.uneasy = key
    if late:
        return f"{late.warns} Ask again if you want to sleep all the same."
    return (f"{here.no_night} You could sleep here all the same, but you would "
            "wake up worn. Ask again if you want to.")


def _too_late(campaign: Campaign, module: Module, *, more: int = 0,
              ) -> deadline_mod.Deadline | None:
    """What the party has missed, or would with `more` nights. #2206."""
    return deadline_mod.tight(module.deadlines, campaign.due, campaign.visited,
                              campaign.rests + more)


def _lose_to_time(campaign: Campaign, module: Module, made: Step) -> bool:
    """Is it over because the party slept too long? It is then said. So is a prisoner
    nobody came for in time."""
    away_mod.time_up(campaign, made)
    missed = _too_late(campaign, module)
    if missed is None or campaign.ended:
        return False
    campaign.scene, campaign.fork, campaign.ended = "", "", "late"
    made.next_id = ""
    made.say("Time ran out: the adventure is lost.", "scene", missed.lost)
    return True


def why_not_rest(campaign: Campaign, module: Module, *, night: bool,
                 here: Scene | None = None) -> str:
    """What stops the party resting now, in words for the players, or `""`.

    `here` is the scene being played. Between scenes it is the one just left.
    """
    if campaign.finished or not campaign.party.sheets:
        return "There is nobody left to rest."
    if here is None and (campaign.put_off or campaign.called):
        return "Not now. Something else comes first."
    if here is None:
        here = next((module.scenes[s] for s in reversed(campaign.visited)
                     if s in module.scenes), None)
    if here is not None and here.no_rest:
        return here.no_rest
    if why := raising.at_blows(campaign, module):
        return why
    if not night:
        return ""
    if here is not None and here.no_night and not here.night_costs \
            and not _cleared(campaign, here):
        return here.no_night
    # **A night is once a day, as printed, and otherwise only the page refuses
    # one.** Nothing done since the last means it is still that day. #2028.
    if _already_rested(campaign, module):
        return "You have already slept today."
    return ""


def rest(campaign: Campaign, module: Module, *, night: bool = False,
         made: Step | None = None) -> Step:
    """The party stops between scenes: five minutes, or a night. #1981.

    > *"A short rest allows a creature to regain the use of encounter powers
    > and spend healing surges to regain hit points."*

    Whoever plays may ask for either. Refused, it says what stops them and
    nothing changes. **The rest a lost scene cost is spent here too**, or the
    penalty would be paid by whichever rest scene came next, chapters later.
    """
    here = next((module.scenes[s] for s in reversed(campaign.visited)
                 if s in module.scenes), module.scenes[module.start])
    if made is None:
        made = Step(scene=here)
    if why := (why_not_rest(campaign, module, night=night)
               or (_warning(campaign, module, here) if night else "")):
        made.outcome = "refused"
        made.say(f"No {'night' if night else 'short'} rest: {why}", "note", why)
        return made
    if not campaign.denied and _broken(campaign, module, here, made, night=night):
        made.outcome = "broken"
        return made
    campaign.camps.append([len(campaign.visited), int(night)])
    if campaign.denied:
        campaign.denied = False
        campaign.woke_fresh = campaign.woke_fresh and not night
        made.say("Refused: the scene the party lost cost them this rest, "
                 "so nothing comes back.", "note",
                 "The party gets nothing from this rest, because of what it "
                 "lost earlier.")
        return made
    if night and here.asleep:
        made.say(here.asleep, "scene")
    _sleep(campaign, module, here, made, night=night)
    return made


def _sleep(campaign: Campaign, module: Module, here: Scene, made: Step, *,
           night: bool) -> None:
    """What a rest gives back, and the night it takes."""
    cost = poor_night(campaign, here) if night else 0
    if night:
        _out_of_the_cold(campaign, here, made)
    if cost:
        for sheet in campaign.party.sheets:
            sheet.withheld[POOR_SLEEP] = cost
    campaign.party.rest(extended=night)
    friends.rest(campaign, night=night)
    if night:
        campaign.woke_fresh = True
        they_sleep_too(campaign)
        campaign.encounters = 0
        campaign.rests += 1
        _new_day(campaign)
        campaign.told_worn = False
        _illness(campaign, here, made)
        if not campaign.party.sheets:
            return
        # One an adventure is what to expect, and nothing holds them to it.
        less = f", {plain.some(cost, 'healing surge')} short" if cost else ""
        made.say(f"Extended rest: everything back{less}. Night "
                 f"{campaign.rests} of this adventure.", "note",
                 "The party takes a long rest, and gets everything back."
                 if not cost else
                 "The party sleeps badly. Everything else comes back, but "
                 f"each of you starts the day{less}.")
    else:
        made.say("Short rest: encounter powers back, surges spent to heal.",
                 "note",
                 "The party takes a short rest, and patches itself up.")
    if night:
        _lose_to_time(campaign, module, made)
        _dealers(campaign, module, made)


def _illness(campaign: Campaign, here: Scene, made: Step) -> None:
    """Each disease after a long rest. One of them can be the end of a hero. #1389."""
    for line in affliction.tick(campaign.party, seed_for(campaign, here, "disease")):
        made.say(line, line.kind)
    campaign.bury()
    if not campaign.party.sheets:
        campaign.scene, campaign.fork, campaign.ended = "", "", "wiped"


def bring_back(campaign: Campaign, module: Module, at: int) -> Step:
    """The party has a dead hero back: `at` is a place in `raising.offers`. #2201.

    It takes eight hours, so the party sleeps while it is done, wherever it is:
    they carry the body somewhere quiet first. If they have slept today already
    the night passes and gives them nothing more. Raises `ValueError` with the
    reason if it cannot be done.
    """
    here = next((module.scenes[s] for s in reversed(campaign.visited)
                 if s in module.scenes), module.scenes[module.start])
    if why := raising.at_blows(campaign, module):
        raise ValueError(why)
    made = Step(scene=here)
    cost, slept = raising.price(), _already_rested(campaign, module)
    slot, priest = raising.back_in(campaign, module, at)
    name = _who(campaign, slot)
    made.say(f"{name} is back: {cost} gp{'' if priest else ' and a scroll'}, and -1 for "
             f"{raising.WEAK_FOR} milestones.", "scene",
             (f"The party carries {name} to {priest}, who works through the night. It "
              f"costs {cost} gold." if priest else
              f"The party carries {name} somewhere quiet and works through the "
              f"night. It costs {cost} gold and uses up the scroll.")
             + f" By morning {name} opens their eyes. {raising.weak(name)}")
    campaign.told.remember(
        name, f"{name} died, and the party brought them back to life.",
        where=campaign.scene or here.id)
    campaign.camps.append([len(campaign.visited), 1])
    if slept:
        campaign.rests += 1
        _lose_to_time(campaign, module, made)
    else:
        _sleep(campaign, module, here, made, night=True)
    return made


def _broken(campaign: Campaign, module: Module, here: Scene, made: Step, *,
            night: bool) -> bool:
    """Does something the page prints break this rest? #2029.

    One that is only told leaves the party to lie down again, and that is
    another throw. One that is played comes next: what the party was on its
    way to waits in `put_off`, and so does a night it was having.
    """
    for i, table in enumerate(module.unquiet):
        kept = campaign.unquiet.setdefault(str(i), {})
        while True:
            event, got = unquiet_mod.throw(
                table, kept, here.id, night=night,
                been=[*campaign.visited, campaign.scene],
                seed=seed_for(campaign, here, "unquiet"))
            if event is None:
                break
            made.say(f"Threw {got}: the rest is broken.", "note", event.says)
            if event.grips is not None:
                grip_mod.take_hold(
                    campaign, event.grips, seed_for(campaign, here, "grips"))
            if event.sells is not None:
                asked.begin(campaign, kept, event.least)
            if event.scene:
                campaign.put_off, campaign.scene = campaign.scene, event.scene
                campaign.wants_rest = "night" if night else ""
                return True
            if event.calls and _come(campaign, module, table, event.calls):
                campaign.wants_rest = "night" if night else ""
                return True
    return False


def _come(campaign: Campaign, module: Module, table: unquiet_mod.Unquiet,
          calls: unquiet_mod.Calls) -> bool:
    """The room that hears it is played next. False if nobody is left to come."""
    at = next((s for s in reversed(campaign.visited) if s in table.where), "")
    room = calls.heard(at)
    if not room or room in campaign.visited or not campaign.scene:
        return False
    if room == campaign.scene:
        campaign.fork = ""      # its own doors are asked about afterwards
    else:
        campaign.put_off, campaign.scene = campaign.scene, room
    campaign.called = at
    return True


def _come_out(module: Module, at: str, scene: Scene) -> Scene:
    """`scene`, fought where the party lay, so without what its own room has."""
    says = next((e.calls.says for t in module.unquiet for e in t.events
                 if e.calls and e.calls.heard(at) == scene.id), "")
    if not says:
        return scene
    here = module.scenes[at]
    return replace(
        scene, sets=says, terrain=here.terrain, going=here.going, room=here.room,
        solid=here.solid, map=here.map, features=(), traps=(), dangers=(), bars=None,
        obstacles=(), notices=(), ambush=None, sneak=False, readiness="ready")


def _should_sleep(campaign: Campaign, module: Module, made: Step) -> bool:
    """Is somebody worn out by a fight, where nothing on the page is against a night?"""
    return bool(
        worn_out(campaign) and made.scene.kind == "combat"
        and not why_not_rest(campaign, module, night=True)
        and not _too_late(campaign, module, more=1)
        and not poor_night(campaign, made.scene))


def _breather(campaign: Campaign, module: Module, made: Step, *,
              before: bool = False) -> None:
    """Whatever rest is owed between two scenes. #1981.

    Called after a scene, and again **before** the next for a campaign saved
    when the party could not rest. That one is silent if it is refused: it
    was said as the last scene ended.
    """
    if campaign.party.sheets:
        _nobody_to_pick(campaign, made)
    if (campaign.put_off or campaign.called) and (
            before or made.outcome == "broken"):
        return      # what broke the last one is still to be played
    wants, campaign.wants_rest = campaign.wants_rest, ""
    if campaign.finished or not campaign.party.sheets \
            or module.scene(campaign.scene).kind == "rest":
        return
    outcome = made.outcome
    # With no player to ask, the party does it as soon as it can. #2201.
    alone = "human" not in {
        *(campaign.controls(i) for i in range(len(campaign.party.sheets))),
        *(d.control for d in campaign.dead)}
    if not before and alone:
        while (at := next((o["at"] for o in raising.offers(campaign, module) if o["ask"]),
                          None)) is not None and not campaign.ended:
            made.lines += bring_back(campaign, module, at).lines
        if campaign.finished:
            return
    slept = False
    if wants == "night":
        slept = rest(campaign, module, night=True, made=made).outcome != "refused"
    owed = wants == "short" or not rested_since_the_last_fight(campaign, module)
    stopped = why_not_rest(campaign, module, night=False)
    # Asked for a night and told there is no time: that is not said twice.
    if owed and not slept and not (stopped and (before or wants == "night")):
        rest(campaign, module, made=made)
    made.outcome = outcome
    # **Said once a day, after a fight**, or nobody thinks to ask. Not where
    # the page would refuse it. #2028.
    worn = worn_out(campaign)
    if before or not _should_sleep(campaign, module, made):
        return
    if alone:
        # Nobody to tell, so they do it. After the short rest, which is what wears a
        # hero out: healing takes the surges. #2310.
        if not (campaign.put_off or campaign.called):
            rest(campaign, module, night=True, made=made)
            made.outcome = outcome
    elif not campaign.told_worn:
        campaign.told_worn = True
        made.say(f"{worn} at {WORN_AT} surges or fewer.", "note",
                 ("One of you is" if worn == 1 else "Some of you are")
                 + " worn out, and a short rest will not put that right. You"
                 " could stop for the night.")


def _due(campaign: Campaign, module: Module, made: Step) -> str:
    """The timeline scene that fires now, or `""`. #965.

    Checked at a scene transition, **ahead of the scene's own exit**: an
    event on the clock happens *to* the party, so a scene the module would
    have gone to next waits its turn rather than being skipped. The entry
    is marked fired either way, so a timed event lands once.

    Three things this gets right and a simpler version would not:

    * **`unless` is read before `when`.** An entry the party has already
      prevented is retired without ever being due, so cancelling a thing
      early does not leave it pending for the rest of the campaign.
    * **A cancelled entry is announced too.** *"The ritual never happens --
      you saw to that"* is the payoff for having prevented it, and a
      silent cancellation is indistinguishable from an entry that was
      never written.
    * **The earliest due entry wins**, not the first in the file, so a
      module's timeline can be written in any order.
    """
    clock = campaign.clock
    ready: list[tuple[int, int, Timed]] = []
    for i, entry in enumerate(module.timeline):
        key = f"{entry.when}{entry.unit}:{entry.scene}"
        if key in campaign.fired:
            continue
        # Prevented: a scene the party played, or a flag they moved.
        stopped = (
            _happened(campaign, entry.unless)
        )
        if stopped:
            campaign.fired.append(key)
            made.say(
                f"Prevented: {entry.scene} will not happen -- "
                f"{entry.unless} saw to that.",
                "note",
                # Not what it was: the party never saw it. #1945.
                "Something that was going to happen now will not, because of "
                "what the party did.",
            )
            continue
        if clock.get(entry.unit, 0) >= entry.when:
            ready.append((entry.when, i, entry))
    if not ready:
        return ""
    ready.sort(key=lambda row: (row[0], row[1]))
    entry = ready[0][2]
    campaign.fired.append(f"{entry.when}{entry.unit}:{entry.scene}")
    if entry.says:
        made.say(entry.says, "note")
    made.say(
        f"On the clock: {entry.scene} happens now ({entry.when} "
        f"{entry.unit}{'' if entry.when == 1 else 's'} in).",
        "note",
        "Time has run out, and something happens now.",
    )
    return entry.scene


def cross_chapter(campaign: Campaign, module: Module, scene: Scene,
                  made: Step, owe: bool = False) -> None:
    """One level each when the party crosses into a higher-written chapter.

    Camille's ruling, 2026-12-13: *"level up in between chapters."*

    **Read literally, because XP cannot pace a multi-chapter adventure.**
    Measured on the 2e module: its fights pay each character about 700 XP
    and reaching level 9 needs 16,500 -- a 24x shortfall that does not even
    buy the first level. So a party written for levels 1 to 9 cannot get
    there by earning, and the chapter boundary is the thing that has to
    move them. `#1836`.

    **The boundary is the pitch level changing.** Every scene carries the
    midrange of its chapter's band, so a scene pitched higher than the one
    before it is the first scene of a later chapter -- in a book whose scenes
    carry one, which is what `Module.by_chapter` asks. Nothing else marks a
    chapter and nothing needs to.

    **One level, not a jump to the band.** A party at or slightly ahead of
    its chapter survives; a level behind is what wiped them. Taking a
    single level per boundary stays at or above the band on a book whose
    chapters step by one, and it reuses `chargen.advance`, which adds to a
    pinned hand rather than re-dealing it (`#1013`).

    This is **not** XP advancement and does not consume any: `reward` keeps
    its own, and a character may take a level from either.
    """
    if not made.next_id or not campaign.party.sheets or not module.by_chapter:
        return
    nxt = module.scenes.get(made.next_id)
    if nxt is None or not nxt.level or nxt.level <= (scene.level or 0):
        return
    if all(s.level >= nxt.level for s in campaign.party.sheets):
        return
    for i, sheet in enumerate(campaign.party.sheets):
        if sheet.level >= nxt.level:
            continue
        try:
            _grow(campaign, i, owe)
        except ValueError as refused:
            # The heroic ceiling, said once rather than per character.
            made.say(f"the chapter ahead is written for level {nxt.level} "
                     f"and {refused}", "note",
                     "A new chapter begins. The party is already as high a "
                     "level as this game goes.")
            return
    made.say(
        f"the next chapter is written for level {nxt.level}, so the party "
        f"takes a level -- now "
        + ", ".join(f"{s.cls} {s.level}" for s in campaign.party.sheets),
        "note",
        "A new chapter begins, and the party grows stronger: "
        + plain.listed([f"{_who(campaign, i)} is level {s.level}"
                        for i, s in enumerate(campaign.party.sheets)]) + ".",
    )


def ways_on(campaign: Campaign, module: Module) -> tuple[doors_mod.Door, ...]:
    """The doors to ask about now, the book's own first, or `()`. #2180.

    Nothing to ask while what broke a rest is still to be played.
    """
    if not campaign.fork or campaign.put_off or campaign.finished:
        return ()
    return module.ways(module.scenes[campaign.fork], campaign.visited,
                       _unfound(campaign, module))


def town_map(campaign: Campaign, module: Module) -> dict[str, Any] | None:
    """The party's own map of a town, or of the rooms it has been in where there are
    doors to choose from. None while they have none. #1795.

    What they found out at a place is noted at it: the same words they were told.
    """
    found: dict[str, list[str]] = {}
    for scene in module.scenes.values():
        for item in scene.finds:
            held = campaign.told.find(item.about)
            if held and item.says in [f.text for f in held.facts]:
                found.setdefault(scene.id, []).append(item.says)
    here = campaign.visited[-1] if campaign.fork and campaign.visited else campaign.scene or ""
    town = module.town
    if town is None:
        return plan_mod.shown(
            module.plan, module.scenes, [*campaign.visited, here], ways_on(campaign, module),
            here, _unfound(campaign, module), found)
    if (town.given_in or town.opens) not in campaign.visited:
        return None
    notes = {p.id: [n for s in p.scenes for n in found.get(s, ())] for p in town.places}
    return town_mod.shown(town, campaign.visited, ways_on(campaign, module),
                          "" if campaign.bound else here, notes)


def _near(campaign: Campaign, module: Module, scene: Scene) -> tuple[str, ...]:
    """In a town, what is open to a party that has come to a fight, or (). #1795.

    There is no creeping past what they came for, what somebody asked them to do there,
    those who lie in wait, or a room they have run from.
    """
    town = module.town
    if (town is None or town.of(scene.id) is None or not town.open(campaign.visited)
            or campaign.called or campaign.put_off
            or not campaign.party.sheets):
        return ()
    known = scene.id in {*town.needs, *campaign.left, *(q.done_when for q in module.quests)}
    here = module.scenes[campaign.visited[-1]]
    back = len(module.ways(here, campaign.visited, _unfound(campaign, module))) > 1
    past = not known and not scene.ambush
    # Those who lie in wait, or have seen the party run, are ready for it. Where the page
    # has it come up quietly anyway, that is what going in is.
    plan = not scene.ambush and scene.id not in campaign.left and scene.readiness not in CAUGHT
    return (town_mod.IN, *([town_mod.UP] * (plan and not scene.sneak)),
            *([town_mod.LURE] * plan), *([town_mod.PAST] * past), *([town_mod.BACK] * back))


def _on_the_way(campaign: Campaign, module: Module, made: Step) -> None:
    """In a town, one of its `roaming` fights may find the party as it goes. #1795."""
    town = module.town
    place = town.of(campaign.scene) if town and town.open(campaign.visited) else None
    if (town is None or place is None or not campaign.party.sheets
            or campaign.scene in town.follow):
        return
    dice = _stream(campaign, module.scenes[campaign.scene], f"way:{len(campaign.visited)}")
    about = [s for s in town.roaming if s not in campaign.visited]
    if about and dice.random() < town_mod.MEETS:
        campaign.bound = campaign.scene
        campaign.scene = made.next_id = dice.choice(about)
        made.say(f"On the way to {place.name}: {campaign.scene}.", "note",
                 f"You are on your way to {place.name}, and don't get there yet.")


def take(campaign: Campaign, module: Module, to: str = "", *,
         made: Step | None = None, owe: bool = False) -> Step:
    """The party goes through a door: `Door.to`, or `""` for the book's way.

    Raises `ValueError` for one that is not in `ways_on`. A new chapter begins
    here, so what comes back may say that everybody has gained a level.
    """
    ways = ways_on(campaign, module)
    if to and to not in {d.to for d in ways}:
        raise ValueError(f"no door leads to {to!r} from here")
    left = module.scenes.get(campaign.fork)
    if made is None:
        made = Step(scene=left or module.scenes[campaign.scene])
    if ways and left is not None:
        campaign.scene = made.next_id = to or ways[0].to
        campaign.fork = ""
        cross_chapter(campaign, module, left, made, owe)
        _on_the_way(campaign, module, made)
        _dealers(campaign, module, made)
    return made


def _dealers(campaign: Campaign, module: Module, made: Step) -> None:
    """What happens by itself between two scenes: things are sold (#2244), a
    computer's heroes are cured (#1389), and those nobody plays go shopping (#2261)."""
    def say(line: Line) -> None:
        made.say(line, "note")

    sale.settle(campaign, module, say)
    sale.sell_spare(campaign, module, say)
    made.lines += cure.by_themselves(campaign, module)
    shop.by_themselves(campaign, module, say)
    made.lines += gloss.by_themselves(campaign, module)


def step(
    campaign: Campaign, module: Module, *,
    choice: str = "", choose: Chooser | None = None, record: bool = True,
    director: beat_mod.Director | None = None,
    ask_human: beat_mod.AskHuman = beat_mod.silent,
    narrate: Callable[[Line], None] | None = None,
    god: bool = False,
    held: Callable[[str], bool] | None = None,
    may_end: Callable[[beat_mod.Playing], bool] | None = None,
    owe: bool = False,
    picks: bool = False,
    watch: Callable[[challenge_mod.Running], None] = lambda _run: None,
    seat: Seat | None = None,
    whither: doors_mod.Ask | None = None,
    later: bool = False,
    leave: away_mod.Ask | None = None,
    near: town_mod.Near | None = None,
    spend: challenge_mod.Spend | None = None,
) -> Step:
    """Play the scene the campaign is on and advance it.

    `spend` is asked, after a success at a hard number in a challenge that has advantages,
    whether to count it twice, take back a failure or keep it. None is what is sensible.
    #2375.

    `near` is asked before a fight at a place in a town: in, past it, or back.
    None goes in. #1795.

    `leave` is asked at the top of every turn of a fight whether the party runs from
    it. None is a party that fights to the end. #2245.

    `whither` is asked once the scene is over and there is more than one way
    on. None is the book's own order. `later` leaves that question open for
    `ways_on` and `take`, so the scene can be written down first: a player may
    stop for the night there. #2180.

    `seat` plays the heroes a person holds in a fight. None is the computer
    for everybody.

    `owe` leaves a level's choices to whoever plays the hero: `owing`, `settle`.

    `choice` names which exit to take and is honoured **only if the scene
    lists it** -- the same refusal `dm.py`'s tool makes. A campaign that can
    jump anywhere is not a campaign.

    `held` is the **frontier gate** for a module still being imported: given
    a scene id it says whether that scene is not yet built. `None` is every
    caller that exists today and the path below is unchanged for them.

    `may_end` is asked, at a real prompt only, whether a scene that has run
    out of beats is actually finished -- `#1765`. `None` is every headless
    caller and the scene then ends exactly where it ended before.
    """
    if campaign.finished:
        raise CampaignOver("this campaign is over.")
    scene = module.scene(campaign.scene)
    # In `sets`, so the DM is told the same ending the players are. #2069.
    if more := [r.says for r in scene.read_if if r.holds(campaign.quests)]:
        scene = replace(scene, sets="\n\n".join(filter(None, [scene.sets, *more])))
    if scene.warned and scene.warned.told(campaign.fled, campaign.lost):
        scene = replace(
            scene, readiness=scene.warned.readiness or scene.readiness,
            sneak=False,
            sets="\n\n".join(filter(None, [scene.sets, scene.warned.says])))
    elif scene.ambush and scene.ambush.told:
        scene = replace(scene, ambush=None)
    if scene.kind == "combat":
        ready, waits = long_mod.roused(campaign, module, scene)
        if ready:
            scene = replace(scene, sneak=False, readiness="ready" if (
                scene.readiness in CAUGHT) else scene.readiness)
        if waits and scene.readiness not in CAUGHT:
            scene = replace(scene, sneak=False, ambush=scene.ambush or waits)
    if scene.id in campaign.left:
        scene = away_mod.ready(scene)
    if campaign.called:
        scene = _come_out(module, campaign.called, scene)
    scene = friends.who_came(campaign, scene)
    if any(a.if_done or a.unless_done for a in scene.affordances):
        scene = replace(scene, affordances=tuple(
            a for a in scene.affordances if a.offered(campaign.quests)))
    made = Step(scene=scene, echo=narrate, watch=watch)
    ran = {who: list(hps) for who, hps in campaign.fled.get(scene.id, {}).items()}

    # **The frontier gate, asked before anything is played and before any
    # campaign state moves.** A streaming import gives the runner a module
    # whose far side is a thin placeholder, and a thin scene is *worse* than
    # a missing one: measured, it emits zero lines and takes 5ms, so a party
    # walks the whole unbuilt tail in under a second and arrives at a scene
    # with no exits -- which sets `campaign.ended` on the transition, where
    # nothing can ever relabel it, and the campaign is permanently over.
    #
    # So the hold is a **refusal to start**, not a redirect: nothing is
    # said, nothing is visited, nothing is recorded, `campaign.scene` does
    # not move. The caller may retry the identical call and get the scene
    # the moment the enricher has built it. Returning here rather than
    # steering `next_id` is what keeps it idempotent -- a redirect would
    # append to `visited` every time it fired.
    #
    # `"held"` is deliberately not in `tension.DECIDED`, so a hold cannot
    # reach `campaign.record` and tilt the next scene's difficulty.
    if held is not None and held(campaign.scene):
        made.outcome = "held"
        made.say(
            "The way ahead is still being read. Nothing happens yet.",
            "note",
        )
        return made

    # A hero the rules have changed since the last time. Said once. #2400, #2385.
    for told in campaign.changed:
        made.say(told, "note", told)
    campaign.changed = []
    if ways_on(campaign, module):
        # Nobody said which door, so it is the book's.
        take(campaign, module, made=made, owe=owe)
        made.next_id = ""
    _breather(campaign, module, made, before=True)

    if due := _in_the_way(campaign, module):
        _hurdle(campaign, module, due, made, choose, director, ask_human, owe, picks,
                spend)
        if not campaign.party.sheets:
            campaign.scene, campaign.ended = "", "wiped"
        return _onward(campaign, module, made.scene, made, None, record=record, owe=owe)

    # One line per paragraph. The read-aloud text an adventure prints is
    # several paragraphs and `importer.read_aloud` keeps the breaks, so
    # saying it as a single line puts a bare newline in the middle of an
    # indented block and loses the indent for everything after it.
    # A challenge cut out of the talk before it opens on the same words, which the DM still
    # needs and the player has just read. #2500.
    last = campaign.visited[-1] if campaign.visited else ""
    shown = module.scenes[last].seen.split("\n\n") if (
        scene.kind == "skill_challenge" and last in module.scenes) else []
    for paragraph in scene.seen.split("\n\n"):
        if paragraph.strip() and paragraph not in shown:
            made.say(paragraph.strip(), "scene")

    stake(scene, made)

    if scene.kind == "roleplay":
        # **The roleplay kind only**, which is the kind `#1765` is about.
        # A vignette is deliberately left out: it concludes on `DUG_IN`,
        # the printed *"if the players remain dug in, move to the next
        # stage"*, and offering to extend that would reopen a scene the
        # page says to close. Camp talk before a rest is left out for now
        # and is the obvious second candidate.
        _roleplay(campaign, module, scene, made, director, ask_human,
                  may_end=may_end)
    elif scene.kind == "combat":
        may = _near(campaign, module, scene) if near is not None else ()
        does = near(may) if near is not None and len(may) > 1 else town_mod.IN
        if does == town_mod.BACK and does in may:
            # Not over and not lost: it is there when they come again.
            made.outcome, made.next_id = "back", scene.id
            made.say("The party turns back.", "scene")
            campaign.fork = campaign.visited[-1]
            return _onward(campaign, module, scene, made, whither, record=record, owe=owe)
        look_round(campaign, module, scene, made)
        if god:
            _win(scene, made)
        else:
            _fight(campaign, module, scene, made, record=record, seat=seat, leave=leave,
                   does=does if does in may else town_mod.IN)
        if made.outcome == "past":
            # What lies there is still with those who were not beaten.
            scene = replace(scene, treasure=None, finds=(), grants=())
        if made.leaving is not None:
            return _ran(campaign, module, scene, made, choose=choose, director=director,
                        ask_human=ask_human, record=record,
                        ask=later or whither is not None, whither=whither, owe=owe)
        if made.beaten and made.outcome == "lost":
            return _beaten(campaign, module, scene, made, whither=whither, record=record,
                           ask=later or whither is not None, owe=owe)
        if made.outcome in ("won", "skipped"):
            away_mod.won(campaign, scene, made)
    elif scene.spans:
        _long_begins(campaign, module, scene, made)
    elif scene.kind == "skill_challenge":
        _challenge(campaign, module, scene, made, choose,
                   director, ask_human, spend=spend)
    elif scene.kind == "puzzle":
        _puzzle(campaign, module, scene, made, ask_human)
    elif scene.kind == "vignette":
        _vignette(campaign, module, scene, made, director, ask_human)
    elif scene.kind == "rest":
        # **The camp conversation, before the sleep.** A rest scene was one
        # canned line and had nowhere to put *"you make camp and the rain
        # finally stops"* -- Camille's complaint on #937, and the half that
        # kept it open. `_roleplay` returns at once unless the author wrote
        # an npc, an affordance or a lore row, so every converted module
        # prints exactly what it printed before.
        #
        # **Before the rest resolution, and the ordering is load-bearing.**
        # `_roleplay` lays a board through `table.lay`, and `Table.strike`
        # harvests the board's own counts back over every sheet, so beats
        # running *after* the restoration write a board's resource state on
        # top of it. Measured on a rested party:
        #
        #     rested   hp None, surges None      "unset, so full"
        #     struck   hp 56, surges 12          concrete
        #
        # No resource is lost today -- the arming-is-not-spending rule
        # holds -- but the record stops saying "rested" and starts saying
        # "at 56 of 56", and anything a future beat spends would be baked
        # in on top of the restoration. Resting last makes the rest the
        # last word, which is the order a reader would assume anyway: you
        # talk at camp, then you sleep. A plant that moves this call below
        # the rest turns **two** assertions in `drivers.camp_talk` red.
        #
        # The cost is that a dying character does not speak at camp. That
        # is #808's rule rather than a new one, and the rest then stands
        # them up -- the right sequence rather than a character silenced
        # after having already been healed.
        _roleplay(campaign, module, scene, made, director, ask_human)
        # **An extended rest the lockout refuses becomes a short one, and
        # says so.** The printed rule stops another extended rest beginning;
        # it says nothing against the five minutes of a short one, and a
        # party that stopped to rest getting *nothing* would be inventing a
        # harsher rule than the page. Refusing outright is the other
        # defensible reading -- what is not defensible is doing it silently,
        # which is how three rests in a row passed unremarked. #993.
        refused = scene.extended and _already_rested(campaign, module)
        # **A rest a lost scene denied.** The flag is spent here rather
        # than lingering: one rest is forfeited, not every rest after it.
        # A flag nothing clears is a party that never rests again. #975.
        denied = campaign.denied
        campaign.denied = False
        if scene.extended and not refused:
            campaign.woke_fresh = not denied
        if denied:
            made.say(
                "Refused: the scene the party lost cost them this rest, "
                "so nothing comes back.",
                "note",
                "The party gets nothing from this rest, because of what it "
                "lost earlier.",
            )
        else:
            _out_of_the_cold(campaign, scene, made)
            campaign.party.rest(extended=scene.extended and not refused)
            friends.rest(campaign, night=scene.extended and not refused)
        if denied:
            pass
        elif refused:
            made.say(
                "Refused: an extended rest is once per day and the party "
                "has had one with nothing since, so this is a short rest "
                "-- encounter powers back, surges spent to heal.",
                "note",
                "The party had a long rest too recently to have another, so "
                "this is a short one.",
            )
        elif scene.extended:
            # **The reset, which is the half that makes the counter mean
            # anything.** The printed rule counts encounters *between*
            # extended rests, and `Party.rest` already drops unspent action
            # points back to one -- so without this the count would run for
            # the whole module and every later fight would claim milestones
            # the party had rested away. #968.
            they_sleep_too(campaign)
            campaign.encounters = 0
            #: The other unit a timeline entry can be due in. Counted here
            #: rather than derived from `visited`, because deriving it would
            #: need the module to ask which of those scenes were extended.
            campaign.rests += 1
            _new_day(campaign)
            campaign.told_worn = False
        if not refused and not denied:
            # The refusal note above already says what the party got, so
            # this would otherwise print "Extended rest: everything back"
            # directly underneath a line saying they did not get one.
            made.say(
                f"Extended rest: everything back. Night {campaign.rests} of "
                "this adventure."
                if scene.extended
                else "Short rest: encounter powers back, surges spent to heal.",
                "note",
                "The party takes a long rest, and gets everything back."
                if scene.extended
                else "The party takes a short rest, and patches itself up.",
            )
            # **A disease moves at the end of an extended rest, and only
            # there.** The printed rule is one check per extended rest, so
            # a short rest leaves a stage where it is -- five minutes is
            # not what a disease responds to. Guarded on `refused` with
            # the benefit above it for the same reason the note is: a rest
            # the lockout refused did not happen, so nothing may improve
            # on the strength of it. #948.
            if scene.extended:
                _illness(campaign, scene, made)

    # **Count the encounter and pay the milestone, after the scene played.**
    # Weighted by the printed rule rather than flat -- see
    # `Scene.counts_toward`. Counted whatever the outcome: the page says
    # "encounters the characters complete", a fight they lost ends the
    # campaign anyway, and crediting only wins would make a hard-won draw
    # worth less than a walkover. #968.
    before = campaign.milestones
    campaign.encounters += scene.counts_toward(module.party_level)
    if campaign.milestones > before:
        for i, sheet in enumerate(campaign.party.sheets):
            if affliction.gains_points(sheet):
                sheet.action_points += campaign.milestones - before
            else:
                made.say(f"{_who(campaign, i)} is too ill to gain an action point.", "note")
            was, sheet.weak = sheet.weak, max(0, sheet.weak - campaign.milestones + before)
            if was and not sheet.weak:
                made.say(f"{_who(campaign, i)} is no longer weak from being dead.", "note")
        made.say(
            f"Milestone {campaign.milestones}: an action point each, "
            f"{campaign.encounters} encounters since the last extended rest.",
            "note",
            "The party has kept going without a long rest, and each of them "
            "gains an action point.",
        )

    quests(campaign, module, scene, made)
    if not scene.spans:         # that pays once it is settled: `_hurdle`
        reward(campaign, module, scene, made, owe)
        hoard(campaign, module, scene, made, picks)
        learn(campaign, scene, made)
        search(campaign, scene, made)
    were_up = falls_mod.standing(campaign)
    charge(campaign, scene, made)

    # **The hours the scene took, before the grant and after the body.**
    # A scene that spends a surge on the weather has to do it whatever kind
    # of scene it is -- a conversation on a mountainside is as cold as a
    # fight on one -- so this sits outside the kind dispatch. #971.
    weather(campaign, module, scene, made)

    # **After the weather, not before, and it matters on one board.** Both
    # charge surges and both read `sheet.surges`, so whichever runs second
    # sees the first one's spending -- and a party that has already paid
    # for the cold is correctly nearer to the "no surges left, take damage
    # equal to level" branch when the thirst is charged. Running
    # deprivation first would let the same party pay both from a full pool.
    #
    # The order is the page's too: environmental danger is the paragraph
    # above the rule of three, and a day is a day of both.
    deprive(campaign, module, scene, made)

    # **Beside the weather and for the same reason.** A journey is
    # time passing, so it happens whatever kind of scene declared
    # it -- a module can walk the party somewhere and then talk. #937.
    travel(campaign, module, scene, made)
    falls_mod.tend(campaign, were_up, seed_for(campaign, scene, "falls"), made)
    if campaign.long and campaign.party.sheets:
        _long_news(campaign, module, scene, made, ran, owe, picks)

    # **After the body, so a fight's grant is a reward rather than a loan.**
    # Unconditional on the outcome, which is the smallest honest version:
    # the page hands the poultice over in the conversation itself, and
    # making it depend on winning would be inventing a rule the module does
    # not print. #935.
    if campaign.party.sheets:
        campaign.found += treasure.given(scene)
    for note in loot.hand_over(
            campaign.party.sheets, scene.grants,
            lambda ref, turn: _given(campaign, ref, turn)):
        made.say(note, "note")

    hidden = _unfound(campaign, module)
    # Where next. A challenge routes on its result when the module says so;
    # everything else takes the named exit or the first one.
    campaign.called = ""
    broke_a_rest = bool(campaign.put_off)
    if broke_a_rest:
        # And the party goes on as it was. #2029.
        made.next_id, campaign.put_off = campaign.put_off, ""
        free = False
    elif campaign.bound and not (module.town and module.town.goes_on(
            scene, campaign.visited)):
        # What found the party on its way through town is over.
        made.next_id, campaign.bound = campaign.bound, ""
        free = False
    elif made.next_id:
        # A roleplay scene left through an affordance's `leads_to`, which the
        # module wrote and the model could not have chosen.
        free = False
    elif scene.kind == "skill_challenge" and (scene.on_success or scene.on_failure):
        wanted = scene.on_success if made.outcome == "won" else scene.on_failure
        made.next_id = wanted or module.next_of(
            scene, choice, campaign.visited, hidden)
        free = not wanted
    else:
        made.next_id = module.next_of(
            scene, choice, campaign.visited, hidden)
        free = True

    # **The record the next scene is pitched from.** Appended after the
    # scene is decided and before the next one is chosen, so a campaign
    # reloaded mid-module pitches from the same history. #977.
    if made.outcome in tension.DECIDED:
        campaign.record.append(made.outcome)
    campaign.visited.append(scene.id)
    for sid in long_mod.run_out(campaign, module, scene):
        campaign.long[sid]["over"] = "neither"
        made.say(f"{sid}: no scene left for it, so neither won nor lost.", "note",
                 "That is behind the party now, and it never came to a head.")
    for one in deadline_mod.begin(module.deadlines, campaign.due,
                                  campaign.visited, campaign.rests):
        made.say(f"The clock starts: {one.nights} nights until {one.until}.",
                 "scene", one.says)
    # **The timeline, after the tick and instead of the scene's own exit.**
    # `visited` is appended first because the scene just played is part of
    # the count an entry is due against.
    #
    # The override **replaces** the exit rather than deferring it, and that
    # is a real limitation worth stating rather than discovering: a timed
    # scene has to carry its own `exits`, and a module that wants to return
    # to the interrupted thread says so by exiting back to it. Remembering
    # the displaced exit would need another piece of campaign state and a
    # rule for what happens when the timed scene has exits of its own,
    # which is more than the first version of this should decide. #965.
    # Not over what a broken rest put off, or that would be lost.
    timed = "" if broke_a_rest else _due(campaign, module, made)
    if timed:
        made.next_id = timed
    elif (later or whither is not None) and free and not choice \
            and len(module.ways(scene, campaign.visited, hidden)) > 1:
        # The book's own way stands until somebody says another. #2180.
        campaign.fork = scene.id
    # **A wiped party ends the campaign, and it did not.** `finished` is
    # `not campaign.scene`, and a *lost* fight still has exits -- so the
    # runner walked on to the next scene with nobody left, and the next
    # scene being a roleplay crashed outright: `_roleplay` lays a social
    # table through `table.lay`, which spawns one entity per sheet, so an
    # empty party gave `Encounter.start` an empty turn order and
    # `self.order[0]` raised `IndexError`.
    #
    # Measured rather than reasoned: seed 3 of `drivers.fight_aftermath`
    # at party level 4 comes out of its hard fight `outcome='lost'` with
    # `sheets=0`, and the loop's own `if campaign.finished: break` did not
    # fire. The drivers suite **aborted** there, so this one crash was
    # hiding whatever else that suite would have reported.
    #
    # After the timed override, deliberately: a party that no longer
    # exists cannot keep an appointment either.
    #
    # The condition is "no sheets left" rather than "every sheet at 0",
    # because `harvest` drops a dead character outright -- which is also
    # exactly the state that breaks `lay`. A partial loss leaves fewer
    # sheets and plays on, which is unchanged.
    #
    # What a wipe should *mean* beyond stopping is a design question and
    # is not decided here -- retreat, a rescue, a restart are all
    # possible. Ending is the honest floor and strictly better than
    # raising.
    if not campaign.party.sheets:
        made.next_id = ""
    # **Before the scene moves**, so the party that walks into the
    # chapter is the party the chapter was written for. `#1836`.
    # At a fork that waits for `take`, which knows which room it will be.
    if not broke_a_rest and not campaign.fork:
        cross_chapter(campaign, module, scene, made, owe)
    campaign.scene = made.next_id
    if free and not timed and not campaign.fork:
        _on_the_way(campaign, module, made)
    # **Say why it ended, not just that it did.** `finished` is `not scene`,
    # so a module played out and a party wiped out were the same answer --
    # which is the half of `#1230` the crash fix left open, and what
    # Camille's ruling asks be left open *to*: "campaign over should be the
    # default. Let's leave open the option to have other consequences
    # though." A consequence needs to know which happened, and asking a
    # party with no sheets left is too late.
    #
    # Set only on the transition, so a campaign already over is not
    # relabelled by a later call, and a running one keeps the empty string.
    if campaign.party.sheets:
        _lose_to_time(campaign, module, made)
    if not campaign.scene and not campaign.ended:
        campaign.ended = "wiped" if not campaign.party.sheets else "module"
        if campaign.ended == "wiped":
            for paragraph in scene.if_wiped.split("\n\n"):
                if paragraph.strip():
                    made.say(paragraph.strip(), "scene")
    return _onward(campaign, module, scene, made, whither, record=record, owe=owe)


def _ran(campaign: Campaign, module: Module, scene: Scene, made: Step, *,
         choose: Chooser | None, director: beat_mod.Director | None,
         ask_human: beat_mod.AskHuman, record: bool, ask: bool,
         whither: doors_mod.Ask | None, owe: bool) -> Step:
    """The party has left a fight: do they get away, and where are they then? #2245.

    The scene is not over, so it is not in `visited` and pays nothing. It is still
    the next one, unless another door is open. **If it broke a rest, that rest is lost**
    and the party goes on to where it was going, as when it wins.
    """
    broke = bool(campaign.put_off or campaign.called)
    how, turn = made.leaving, len(campaign.camps)
    assert how is not None
    dice = _stream(campaign, scene, f"caught:{turn}")
    for sheet in how.behind:
        away_mod.catch(campaign, scene, sheet, how, dice, made)
    if how.slowest:
        chase = away_mod.chase(scene, turn)
        run = Step(scene=chase, echo=made.echo, watch=made.watch)
        run.say(chase.sets, "scene")
        campaign.behind[chase.id] = how.carried
        _challenge(campaign, module, chase, run, choose, director, ask_human)
        made.lines += run.lines
        made.challenge, made.challenge_tries = run.challenge, run.challenge_tries
        if run.outcome != "won":
            for sheet in how.slowest:
                away_mod.catch(campaign, scene, sheet, how, dice, made)
    if campaign.party.sheets:
        made.say("Away.", "scene", (scene.leaving.says if scene.leaving else "")
                 or "Nobody is behind you any more.")
    if scene.id not in campaign.left:
        campaign.left.append(scene.id)
    campaign.camps.append([len(campaign.visited), 2])
    made.next_id = scene.id
    if campaign.bound:
        # Away from what found them in the town, and on to where they were going.
        made.next_id = campaign.scene = campaign.bound
        campaign.bound, ask = "", False
    if broke:
        # > "should you be able to run from an ambush during a rest? [...] I'd allow it,
        # > with the rest lost" -- "yes" -- Camille, 2026-12-26
        made.next_id = campaign.scene = campaign.put_off or scene.id
        ask = ask and not campaign.put_off
        campaign.put_off = campaign.called = campaign.wants_rest = ""
        # A rest that gave nothing, so none is owed for this fight either.
        campaign.camps.append([len(campaign.visited), 0])
        made.say("The rest is lost.", "note", "There is no more rest here for now, and "
                 "nothing comes back.")
    if not campaign.party.sheets:
        made.next_id = campaign.scene = campaign.fork = ""
        campaign.ended = "wiped"
        for paragraph in scene.if_wiped.split("\n\n"):
            if paragraph.strip():
                made.say(paragraph.strip(), "scene")
    away_mod.rescue(campaign, scene, dice, made)
    if not campaign.ended and scene.id in {
            e.scene for t in module.unquiet for e in t.events}:
        away_mod.trail_lost(campaign, scene, dice, made)
    if campaign.ended:
        made.next_id = ""
    elif ask and campaign.visited and len(module.ways(
            module.scenes[campaign.visited[-1]], campaign.visited,
            _unfound(campaign, module))) > 1:
        campaign.fork = campaign.visited[-1]
    return _onward(campaign, module, scene, made, whither, record=record, owe=owe)


def _beaten(campaign: Campaign, module: Module, scene: Scene, made: Step, *,
            whither: doors_mod.Ask | None, record: bool, ask: bool, owe: bool) -> Step:
    """All of them have fallen, and some are still dying. What do the foes do? #2394.

    Where the page names a place, that is where they wake. Where it only says they are
    taken alive, they may get out. **Everywhere else the story ends**, and how is told by
    who the foes are: losing is no way out of a fight.
    """
    dice = _stream(campaign, scene, f"beaten:{len(campaign.camps)}")
    page = scene.beaten
    alive_yet = page is not None or (
        scene.leaving is not None and scene.leaving.taken == "prisoner"
        and away_mod.got_out(dice, made))
    if not alive_yet:
        for paragraph in (scene.if_wiped or away_mod.END[made.beaten]).split("\n\n"):
            if paragraph.strip():
                made.say(paragraph.strip(), "scene")
        campaign.fork = campaign.bound = campaign.scene = made.next_id = ""
        campaign.put_off = campaign.called = campaign.wants_rest = ""
        campaign.ended = "taken" if made.beaten == "prisoner" else "wiped"
        return _onward(campaign, module, scene, made, None, record=record, owe=owe)
    nights = (page.nights if page else 0) or dice.randint(1, away_mod.PRISONER_NIGHTS)
    campaign.party.rest(extended=True)
    campaign.rests += nights
    _new_day(campaign)
    campaign.woke_fresh = True
    campaign.camps.append([len(campaign.visited), 1])
    if scene.id not in campaign.left:
        campaign.left.append(scene.id)
    # What they were on the way to when this found them is still ahead.
    onward = campaign.bound or campaign.put_off
    campaign.fork = campaign.bound = ""
    campaign.put_off = campaign.called = campaign.wants_rest = ""
    made.next_id = campaign.scene = page.to if page else onward or scene.id
    if page:
        made.say(page.says, "scene")
    made.say(f"{nights} long rest(s) gone.", "note",
             "A day has gone by." if nights == 1 else f"{nights} days have gone by.")
    if not _lose_to_time(campaign, module, made) and not page and not onward and ask and (
            campaign.visited and len(module.ways(
                module.scenes[campaign.visited[-1]], campaign.visited,
                _unfound(campaign, module))) > 1):
        campaign.fork = campaign.visited[-1]
    return _onward(campaign, module, scene, made, whither, record=record, owe=owe)


def _onward(campaign: Campaign, module: Module, scene: Scene, made: Step,
            whither: doors_mod.Ask | None, *, record: bool, owe: bool) -> Step:
    """Between this scene and the next: a rest, the dealers, and which door."""
    _breather(campaign, module, made)
    _dealers(campaign, module, made)
    if whither is not None and (ways := ways_on(campaign, module)):
        to = whither(ways)
        take(campaign, module, to if to in {d.to for d in ways} else "",
             made=made, owe=owe)
    if record:
        record_scene(campaign, made)
    campaign.note(
        f"{scene.id} ({scene.kind}): {made.outcome}"
        + (f", {made.rounds} rounds" if made.rounds else "")
    )
    return made


def party_line(campaign: Campaign) -> str:
    """One line on how the party is holding up."""
    bits = []
    for sheet in campaign.party.sheets:
        hp = "full" if sheet.hp is None else str(sheet.hp)
        surges = "full" if sheet.surges is None else str(sheet.surges)
        flag = " DOWN" if sheet.down else ""
        # Carried items, as a count rather than a list of refs: the line is
        # read between scenes to spot a number that moved when nothing
        # should have moved it, and four refs in it would bury the hp.
        held = sum(sheet.carried.values())
        bag = f"/{held}i" if held else ""
        bits.append(f"{sheet.cls} {hp}hp/{surges}s{bag}{flag}")
    return "   ".join(bits)
