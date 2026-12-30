"""A skill challenge: so many successes before three failures.

The other half of what a published adventure is made of, and the engine had no
notion of one. `engine/skills.py` rolls a check and announces it properly;
nothing counted the results against each other. #791.

## The printed shape, read rather than remembered

`module.complexity_table()` reads the table out of `rules_complexity`,
which the compendium glossary was imported into (#1001, #1049). Complexity
1 to 5 fixes both how many successes are needed and **what mix of DCs the
checks are rolled at** -- four moderate at complexity 1, eight moderate and
four hard at complexity 5.

That mix is the part a first draft gets wrong. Assuming every primary check
rolls at moderate makes a complexity-5 challenge materially easier than the
printed one, and nothing about the result would look suspicious. The hard
checks come **last** here, so the challenge escalates into the part of it where
the party is already carrying failures; once the listed sequence runs out the
final band repeats, because failures mean more checks get rolled than the table
lists.

**Three failures ends it, and that number does not move with complexity.** The
whole tension of the subsystem is in that constant staying put: a longer
challenge is harder, not merely longer.

## Secondary skills, and the measurement that set the default

A **primary** skill is what the challenge is about and rolls at the band the
mix is up to. A **secondary** skill is a way in from an angle and rolls at the
easy DC, once each.

What a successful secondary is *worth* has two printed readings, and the choice
between them is not cosmetic. Counting it as a success was tried first and the
fixture challenge was then won **5 times out of 5, with three of its four
successes coming from easy-DC secondary rolls** -- the party finds its best
secondary, rolls nine levels below the real DC, and the skills the challenge
named first barely come up. Capping each secondary at one use does not fix it:
there are usually three of them and complexity 1 needs four successes.

So the default is `bonus`: a secondary success adds +2 to the next primary
check and the challenge is still decided on its own skills.

**The `success` reading is gone**, retired in `b2d63e85` -- this paragraph
used to end "a module that plainly means otherwise sets
`secondary_grants: \"success\"`", and such a module is now refused. What a
module writes instead is `grants` on the skill itself, from DMG2's five
printed effects: `bonus`, `cancel`, `reroll`, `open`, `raise_cap`. #984.

## A skill on neither list is refused, not failed

That distinction matters because a model is going to be choosing skills here
(#794). Refusing tells it the move was not available; counting a failure would
let it burn a challenge down by guessing. It is also why `attempt` can return
an `Attempt` that counted nothing -- read `counted`, do not assume.

## Everything rolls through the engine

`table.py` explains why there is a board at all. The consequence here is that
training's +5, a racial bonus, the armour check penalty and a feat answering
`CheckDeclared` are all inside the number before this module sees it. This
module counts. It does no arithmetic on skills.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from itertools import product
from typing import NamedTuple

from combat_engine.dc import BANDS
from combat_engine.dc import dc as dc_for
from combat_engine.engine.events import SkillChallengeEnded

from . import tension
from .module import FAILURES, SECONDARY_BONUS, Scene, advantages
from .table import Table

#: What `Attempt.band` reads when the page printed the DC, so the output
#: says which of the two numbers was used. Deliberately **not** a member of
#: `dc.BANDS`: `dc_for` raises on an unknown band and `tension.band` passes
#: one through untouched, which is the behaviour wanted both times. #1792.
PRINTED = "printed"

#: Picked in place of a skill, and the id the matcher is given: the talk is off. #2237.
ATTACK = "attack"


def standing(run: Running, stake: str = "",
             since: int | None = None) -> str:
    """Where the last check left them, as a note to whoever writes the beat.

    The requirement: *every success must feel like winning the challenge is
    closer, every failure must feel like some consequence is nearer.* So
    this is rebuilt after **every** check rather than at a threshold -- a
    phrase that only moves on the third success leaves the first two
    reading as nothing happening.

    **The cost half has a rung per failure and the ground half does not**,
    because a page allows 3, or at most 6, where `needs` is the complexity's and
    runs to twelve. Five rungs cover it, each clause true of a span rather
    than of a number, so a long challenge repeats a rung rather than
    inventing a sixth. The first draft had **two** rungs on the ground side
    and so said exactly the same sentence for the first two successes of
    every challenge -- which is the thing this function exists to avoid.

    **One dominant direction per outcome, not both at once.** A check that
    landed moves the ground and does not move the cost; a check that missed
    does the reverse. Saying both every time gave a success and a failure
    the same two-clause shape, which is the shape that reads as a status
    line rather than as something changing. The other axis is mentioned
    only when it is genuinely urgent -- a step short of through, or a slip
    from the cost arriving.

    **Written as an instruction to the writer, never as a sentence about
    the world**, and that is the one thing here that came out of a read
    transcript rather than a design. The first version said *"Five more
    steps like that and they are through. And it has caught up with them:
    it will cost them."* -- and the model ended the player-facing paragraph
    with that sentence, verbatim. Every other heading in the DM prompt is
    imperative and none of them is ever echoed; the fact lines are
    declaratives about the world and those are what get copied. A note the
    writer cannot narrate as-is cannot leak as-is.

    **No count, spelled or otherwise.** `run.tally` prints
    `"2/4 successes, 3/3 failures"` and `#1767` is filed on the engine
    announcing its own scaffold: the stake is the part a party can feel and
    the arithmetic is not. The first version spelled the remainder in words
    to dodge the digit check, which dodged the check and not the rule.

    `stake` is the scene's own declared `Cost.says`, so the looming half
    names what is actually at risk. **Given none it names nothing** rather
    than inventing a consequence -- a challenge may legitimately declare no
    cost, and the direction is still true without one.

    Empty until something has actually been rolled: a refused skill did not
    happen, so it moved neither axis and there is no direction to report.

    **`since` is where this beat's attempts begin, and a mixed beat gets a
    third form.** `#1809`: a beat with two characters acting resolves
    twice, and reading only the last attempt handed the DM one direction
    for an exchange that went both ways -- measured on a live narrated
    challenge, where a beat held a missed stealth and a landed perception
    and the note carried only the success. The prose then closed on *"It
    was never in doubt that they would be detected"*, which is the other
    half.

    The two axes stay exclusive for a beat that went one way, for the
    reason above. A beat that went **both** ways is a trade, which is a
    different thing from either, so it says so rather than concatenating
    the two existing clauses -- that would give a mixed beat the
    two-clause status-line shape this function exists to avoid.

    **`since=None` reads the last rolled attempt and nothing else**, which
    is the automatic path: there one `resolve` *is* one beat, so the beat
    and the attempt are the same thing. Defaulting it to `0` instead --
    the whole challenge -- was wrong and the existing assertions in
    `challenge_standing` caught it: once a run held one of each, **every**
    later note became the trade, so the per-check direction this function
    exists to give stopped being per-check.
    """
    rolled = [a for a in run.attempts if a.rolled]
    if since is not None:
        rolled = [a for a in run.attempts[since:] if a.rolled]
    elif rolled:
        rolled = rolled[-1:]
    if not rolled:
        return ""
    left = max(0, run.needs - run.successes)
    spare = max(0, run.limit - run.failures)
    named = f": {stake.strip()}" if stake.strip() else "."
    said = []
    # **Assists are excluded from the split, and that is not a detail.** An
    # assist is `rolled` and carries `success=False`, so counting it as a
    # miss made a beat of one landed primary plus a *helpful* assist report
    # as a trade -- and a beat looks like that constantly: in the fixture
    # challenge, four of nine attempts are assists. Only an attempt that
    # moved the tally in a direction is a direction.
    landed = [a for a in rolled if a.counted == "success"]
    missed = [a for a in rolled if a.counted == "failure"]
    if landed and missed:
        # **A trade, named as one.** Not both existing clauses: see the
        # docstring. No count, per `#1767` -- the stake is what a party can
        # feel and the arithmetic is not.
        said.append(f"Write this beat as a trade rather than a turn of the "
                    f"tide: some of the way through opened, and something "
                    f"was paid for it{named}")
        if left <= 1:
            said.append("Keep the way through in the picture -- they are "
                        "still only a step from it.")
        elif spare <= 1:
            said.append("Keep what it will cost them in the picture -- "
                        "that is still close.")
        return " ".join(said)
    # **The last attempt that MOVED the tally, not simply the last one.** An
    # assist is `rolled` with `success=False`, so a beat of one landed
    # primary followed by a helpful assist read as the cost closing -- the
    # direction inverted on a beat that went well. `#1809`.
    moved = [a for a in rolled if a.counted in ("success", "failure")]
    if not moved:
        return ""
    if moved[-1].success:
        if left == 0:
            said.append("Write the last of it giving way -- this is the "
                        "step that finishes the thing.")
        elif left == 1:
            said.append("Write them a single step short of through, and "
                        "write it as nearly done.")
        elif left == 2:
            said.append("Write them close enough now that the way through "
                        "has started to feel open.")
        elif run.successes == 1:
            said.append("Write the first of it giving: the way through is "
                        "no longer simply shut.")
        elif run.successes * 2 >= run.needs:
            said.append("Write them past the middle of it: more of the way "
                        "through is behind them than ahead.")
        else:
            said.append("Write that as ground gained: the way through is "
                        "nearer than it was.")
        if spare <= 1 and run.failures:
            said.append("Keep what it will cost them in the picture too -- "
                        "that has not moved, and it is still close.")
    else:
        if spare == 0:
            said.append(f"Write the cost as arrived rather than "
                        f"threatened{named}")
        elif spare == 1:
            said.append(f"Write the cost as one slip away{named}")
        else:
            said.append(f"Write the cost as closer than it was{named}")
        if left <= 1:
            said.append("Keep the way through in the picture too -- they "
                        "are still only a step from it.")
    return " ".join(said)


#: What an advantage does with a success at a hard number: count it twice, take back a
#: failure instead of counting it, or stay unspent. #2375.
TWICE, BACK, KEEP = "twice", "back", "keep"



@dataclass(frozen=True)
class Attempt:
    """One roll, and what it did to the tally."""

    slot: int
    cls: str
    skill: str
    band: str
    dc: int
    #: Zero on a refusal, which does not roll -- see `attempt`.
    natural: int = 0
    total: int = 0
    #: The +2 a prior secondary success handed this check, if any.
    carried: int = 0
    #: Who helped, and whether each managed it. `total` counts them.
    helped: tuple[tuple[int, bool], ...] = ()
    success: bool = False
    #: How many characters rolled, how many beat the DC, and how many had
    #: to -- for a group check, where `natural` and `total` are one
    #: character's and say nothing about the party's. Zero on an ordinary
    #: check.
    #:
    #: Recorded for the reason `rerolled` is: a group check that reports a
    #: single d20 is unobservable **as** a group check, so a driver would
    #: have to count `table.check` calls to see it happened and a player
    #: would be shown one roll out of five. #984.
    rolled_by: int = 0
    beat_it: int = 0
    needed: int = 0
    #: True when a banked `reroll` was spent on this check. Recorded rather
    #: than left implicit: a reroll that leaves no trace is an effect
    #: nothing can observe, so a driver would have to diff `run.rerolls`
    #: to see it and a player would never be told it happened.
    rerolled: bool = False
    #: `"success"`, `"failure"`, `"assist"` (a secondary success under
    #: `bonus`), or why it counted for nothing -- `"not a listed skill"`,
    #: `"secondary already used"`, `"over"`.
    counted: str = ""
    #: The advantage spent on it: `TWICE`, `BACK` or neither. #2375.
    spent: str = ""

    @property
    def rolled(self) -> bool:
        return self.counted in ("success", "failure", "assist", "missed")

    @property
    def bought(self) -> str:
        return {TWICE: " (counts twice)", BACK: " (a failure taken back)"}.get(self.spent, "")

    @property
    def aid(self) -> int:
        """What the helpers came to, botches and all."""
        return sum(AID if ok else BOTCH for _, ok in self.helped)

    def __str__(self) -> str:
        mark = {"success": "+", "failure": "-", "assist": ">"}.get(self.counted, ".")
        if not self.rolled:
            return f"{mark} {self.cls:<9} {self.skill:<13} ({self.counted})"
        if self.rolled_by:
            mark = {"success": "+", "failure": "-"}.get(self.counted, ".")
            return (
                f"{mark} {'the party':<9} {self.skill:<13} {self.band:<8} "
                f"{self.beat_it} of {self.rolled_by} beat {self.dc} "
                f"(needed {self.needed}){self.bought}"
            )
        if not self.natural:
            return f"{mark} {self.cls:<9} {self.skill:<13} (can't work here)"
        carry = f" +{self.carried} carried" if self.carried else ""
        if self.helped:
            carry += f" {self.aid:+d} from {len(self.helped)} helping"
        again = " (rerolled)" if self.rerolled else ""
        return (
            f"{mark} {self.cls:<9} {self.skill:<13} {self.band:<8} "
            f"d20={self.natural:<2} total={self.total:<3} vs {self.dc}"
            f"{carry}{again}{self.bought}"
        )


#: Who is asked what to do with an advantage, given the tally before the success is on it
#: and the try that earned it: who, with what, the total and the number.
Spend = Callable[["Running", Attempt], str]


@dataclass
class Running:
    """A challenge in progress."""

    scene: Scene
    level: int
    needs: int
    bands: tuple[str, ...] = ()
    #: The campaign's recent decided outcomes, for `tension.band`. Empty
    #: for a challenge run outside a campaign, which pitches nothing.
    record: list[str] = field(default_factory=list)
    successes: int = 0
    failures: int = 0
    #: How many failures lose it.
    limit: int = FAILURES
    #: How many primary checks have been rolled, which is the index into
    #: `bands`. Secondary checks do not advance it -- they are not part of
    #: the printed mix.
    primaries: int = 0
    #: A secondary success waiting to be spent on the next primary check.
    pending_bonus: int = 0
    attempts: list[Attempt] = field(default_factory=list)
    #: Secondary skills already spent, so the once-each cap can be enforced.
    spent: set[str] = field(default_factory=set)
    #: Successes each primary skill has contributed, for `Scene.cap_for`.
    #: DMG2's ground rule 2 is entirely about the bottleneck this stops:
    #: *"if only one skill does the heavy lifting for the challenge, you
    #: need to rethink the challenge."* #984.
    won_with: dict[str, int] = field(default_factory=dict)
    #: Skills a secondary's `open` effect has made usable as primaries.
    #: DMG2: *"open up the use of another skill in the challenge."* Kept
    #: here rather than mutating `scene.primary`, because a `Scene` is
    #: frozen and is the module's statement -- what the party unlocked is a
    #: fact about this run. #984.
    opened: set[str] = field(default_factory=set)
    #: Extra successes a skill may contribute, over `Scene.cap_for`, from a
    #: secondary's `raise_cap`. DMG2's fifth printed effect.
    cap_bonus: dict[str, int] = field(default_factory=dict)
    #: Rerolls banked by a secondary's `reroll` effect, each spent on the
    #: next primary check that would otherwise fail.
    rerolls: int = 0
    #: The player stopped talking and drew a weapon. #2237.
    attacked: bool = False
    #: Skills the page does not list that somebody was let try, by slot. #2365.
    unlisted: set[tuple[int, str]] = field(default_factory=set)
    #: What a roll meant, once told: true once, however long the challenge lasts. #932.
    said: set[str] = field(default_factory=set)
    #: Stop for now once this many checks have counted. None is played to the end. #2374.
    pause: int | None = None
    #: Advantages left, and who is asked what to do with one. #2375.
    advantages: int = 0
    asks: Spend | None = None

    @property
    def done(self) -> bool:
        """Won, lost or broken off."""
        return (self.attacked or self.successes >= self.needs
                or self.failures >= self.limit)

    @property
    def over(self) -> bool:
        """Is there nothing more to roll, for good or for now?"""
        return self.done or (self.pause is not None and self.pause <= sum(
            a.counted in ("success", "failure") for a in self.attempts))

    @property
    def won(self) -> bool:
        return self.successes >= self.needs and self.failures < self.limit

    @property
    def band_now(self) -> str:
        """The DC band the next primary check faces."""
        if not self.bands:
            return "moderate"
        return self.bands[min(self.primaries, len(self.bands) - 1)]

    @property
    def tally(self) -> str:
        return (
            f"{self.successes}/{self.needs} successes, "
            f"{self.failures}/{self.limit} failures"
            + (f", {self.advantages} advantages left" if self.advantages else "")
        )


def open_challenge(scene: Scene, *, party_level: int = 1,
                   record: list[str] | None = None,
                   behind: int = 0, extra: int = 0) -> Running:
    """Start counting. `scene.level` wins over the party's when it is set.

    `record` is the campaign's recent decided outcomes, which pitch the
    primary band one rung either way. Omitted outside a campaign, where
    there is no record and nothing to react to.
    """
    return Running(
        scene=scene,
        level=scene.level or party_level,
        # Never past what its skills allow, or it could not be won. #1947.
        needs=scene.needs + (extra if scene.most is None else max(
            0, min(extra, scene.most - scene.needs))),
        limit=scene.allowed,
        advantages=advantages(scene.complexity),
        bands=scene.bands,
        record=list(record or []),
        # Never enough to win or lose before a roll. #1931.
        successes=min(scene.ahead, scene.needs - 1) if scene.ahead else 0,
        failures=min(behind, scene.allowed - 1),
    )


def band_of(run: Running, skill: str) -> str:
    """Which DC a skill would roll against, or `""` if it is not listed.

    **`run.opened` counts as primary**, which is what DMG2's *"open up the
    use of another skill in the challenge"* buys: the skill was not listed
    and now scores, at the band the challenge has reached. Read off the run
    rather than the scene because a `Scene` is frozen and states what the
    module wrote; what the party unlocked belongs to this playthrough. #984.
    """
    skill = skill.lower()
    listed = (skill in run.scene.primary or skill in run.opened
              or skill in run.scene.secondary)
    # **A printed DC is not a band, and saying so is the honest answer.**
    # This function's callers want to know a skill is live (`dm.py` filters
    # the enum on it) and what it will face; naming a band for a skill that
    # will roll a printed number is the same lie `#1792` was filed about.
    # An `open`ed skill was never listed, so it carries no printed DC.
    if listed and run.scene.printed_dc(skill):
        return PRINTED
    if skill in run.scene.primary or skill in run.opened:
        return run.band_now
    if skill in run.scene.secondary:
        return "easy"
    return ""


def _shut(run: Running, skill: str) -> bool:
    """Has it failed as often as the page puts up with? #2237."""
    most = run.scene.trying(skill).misses
    return bool(most) and most <= sum(
        a.counted == "failure" and a.skill == skill.lower() for a in run.attempts)


def _capped(run: Running, skill: str) -> bool:
    """Has this skill given every success it may? `cap_bonus` is DMG2's fifth
    printed effect, and only raises a cap there is: lifting an uncapped skill
    would read as a cap of 1."""
    cap = run.scene.cap_for(skill)
    return _shut(run, skill) or (
        bool(cap)
        and run.won_with.get(skill, 0) >= cap + run.cap_bonus.get(skill, 0))


def no_way_left(run: Running) -> bool:
    """Has every skill that counts given all it can? Then nobody can win it."""
    return all(_capped(run, s) for s in (*run.scene.primary, *run.opened))


def faced(run: Running, skill: str) -> tuple[str, int]:
    """The band and the number a check with `skill` rolls against now.

    **A DC the page printed wins over the band**, which is the root rule
    (*"The printed row wins over a printed table"*) applied to
    `rules_complexity`. The escalation and `tension` are both skipped for
    such a skill rather than applied on top: both move a check by a band,
    and a printed DC is not on a band. `band_of` has to agree with this. #1792.
    """
    if run.scene.printed_dc(skill):
        return PRINTED, target_of(run, skill, PRINTED)
    if skill in run.scene.primary or skill in run.opened:
        # **The reactive band, and only on a primary check.** A secondary is
        # already pitched easy by design, so moving it would turn the helping
        # roll into the challenge. The module's own complexity still decides
        # the sequence of bands -- this moves which rung it lands on, never
        # how many rungs there are. #977.
        band = tension.band(run.band_now, run.record, BANDS)
    else:
        band = "easy"
    return band, dc_for(run.level, band)


def listed(run: Running, skill: str) -> bool:
    """Is this one of the challenge's own skills, by now?"""
    return (skill in run.scene.primary or skill in run.opened
            or skill in run.scene.secondary)


def attempt(run: Running, table: Table, slot: int, skill: str,
            helpers: Collection[int] = (), *, allow: bool = False) -> Attempt:
    """One character tries one skill. Rolls only if the attempt can count.

    With `allow`, a skill the page does not list counts too, by the book: against the
    hard number, and once for each hero. Nobody but a player is let. #2365.

    **An attempt that cannot count does not roll.** A refused skill returning a
    rolled d20 would spend a draw from the scene's stream and move every roll
    after it, so two runs differing only in a skill the challenge does not list
    would diverge. That is the reproducibility `replay.py` depends on, one
    level up.
    """
    skill = skill.lower()
    cls = table.party.sheets[slot].cls
    # An `open`ed skill is a primary for the rest of the challenge -- see
    # `band_of`, which has to agree with this or a skill would roll at a band
    # it cannot score at.
    is_primary = skill in run.scene.primary or skill in run.opened
    is_secondary = skill in run.scene.secondary and not is_primary

    def refuse(why: str) -> Attempt:
        made = Attempt(slot=slot, cls=cls, skill=skill, band="-", dc=0, counted=why)
        run.attempts.append(made)
        return made

    if run.over:
        return refuse("over")
    own_idea = allow and not (is_primary or is_secondary)
    if own_idea and (slot, skill) in run.unlisted:
        return refuse("tried once already")
    if not (is_primary or is_secondary or own_idea):
        return refuse("not a listed skill")
    if is_secondary and skill in run.spent and not run.scene.trying(skill).rises:
        return refuse("secondary already used")
    if own_idea and skill in dict(run.scene.fails):
        # The page says it can't work, so there is no die to show.
        run.unlisted.add((slot, skill))
        run.failures += 1
        made = Attempt(slot=slot, cls=cls, skill=skill, band="-", dc=0, counted="failure")
        run.attempts.append(made)
        if run.done:
            table.world.bus.emit(SkillChallengeEnded(scene=run.scene.id, won=run.won))
        return made
    # **A group check may not come through here.** Rolled per character it
    # would score the challenge on *one* character's die, which is strictly
    # easier than the printed rule and indistinguishable in the output from
    # a legitimate success. `group_attempt` is the door. #984.
    if is_primary and run.scene.group_of(skill):
        return refuse("a group check, not one character's")
    # **A primary that has given all it can.** Refused before the roll,
    # like every other refusal here, so a capped skill does not spend a
    # draw from the scene's stream and move every roll after it.
    if is_primary and _capped(run, skill):
        return refuse("skill capped")

    band, target = (("hard", dc_for(run.level, "hard")) if own_idea
                    else faced(run, skill))
    carried = run.pending_bonus if is_primary else 0
    helped = tuple(
        (i, table.check(i, skill, _aid_odds(table, i, skill)[1]).success)
        for i in helpers)
    lift = carried + sum(AID if ok else BOTCH for _, ok in helped)
    rolled = table.check(slot, skill, target - lift)

    # **The bonus is applied by lowering the DC, and the total is reported as
    # the roll plus the carry.** `skills.check` takes a `bonus=` of its own,
    # but that one goes into the event before the resolve callback adds the
    # character's modifier -- which is right for a card's bonus and wrong for
    # this, because an assist is not a property of the character. Lowering the
    # target is the same arithmetic with the event left honest.
    total = rolled.total + lift
    success = total >= target

    # **A banked reroll is spent on a primary that would otherwise fail**, and
    # the second roll stands whatever it is -- DMG2: *"allow a character to
    # reroll another skill check"*, which is a reroll and not a best-of-two
    # with a floor. Spent before the tally so the failure never lands.
    #
    # Rolled through `table.check` again rather than re-reading the first
    # roll, because a reroll is a new die: the carry is already inside
    # `target` and the band has not moved, so the second attempt faces
    # exactly the same number as the first.
    rerolled, spent = False, ""
    if is_primary and not success and run.rerolls:
        run.rerolls -= 1
        rerolled = True
        rolled = table.check(slot, skill, target - lift)
        total = rolled.total + lift
        success = total >= target

    tried = Attempt(slot=slot, cls=cls, skill=skill, band=band, dc=target,
                    natural=rolled.natural, total=total, carried=carried, helped=helped,
                    success=success, rerolled=rerolled, counted="success")
    if is_primary:
        run.primaries += 1
        run.pending_bonus = 0
        counted = "success" if success else "failure"
        if success:
            spent = _scored(run, tried, run.scene.trying(skill).counts)
            run.won_with[skill] = run.won_with.get(skill, 0) + 1
        else:
            run.failures += 1
    elif own_idea:
        run.unlisted.add((slot, skill))
        counted = "success" if success else "failure"
        if success:
            spent = _scored(run, tried, 1)
        else:
            run.failures += 1
    elif success:
        # **A secondary assists and never scores.** The `success` reading
        # was retired on Camille's call -- see `module.SECONDARY_GRANTS`
        # for the three reasons -- so there is one branch here where there
        # were two.
        #
        # **Which assistance, from DMG2's five.** `grants_of` answers
        # `("bonus", "")` for every converted challenge, so this reads as
        # it always did until a module writes a `grants`. #984.
        run.spent.add(skill)
        effect, aimed = run.scene.grants_of(skill)
        if effect == "cancel":
            # *"Cancel out a failure with another skill."* Floored at zero:
            # a challenge with no failures yet has none to take back, and a
            # negative tally would make the next real failure free.
            run.failures = max(0, run.failures - 1)
        elif effect == "reroll":
            run.rerolls += 1
        elif effect == "open":
            run.opened.add(aimed)
        elif effect == "raise_cap":
            run.cap_bonus[aimed] = run.cap_bonus.get(aimed, 0) + 1
        else:
            run.pending_bonus = SECONDARY_BONUS
        counted = "assist"
    elif miss := run.scene.trying(skill).miss:
        # One try, so nobody goes on asking until it works.
        run.spent.add(skill)
        run.pending_bonus = -SECONDARY_BONUS if miss == "harder" else run.pending_bonus
        counted = "missed"
    else:
        # A failed secondary costs a failure and does **not** burn the cap.
        # Charging both would make the easier roll the more expensive one.
        run.failures += 1
        counted = "failure"

    made = Attempt(
        slot=slot, cls=cls, skill=skill, band=band, dc=target,
        natural=rolled.natural, total=total, carried=carried, helped=helped,
        success=success, rerolled=rerolled, counted=counted, spent=spent,
    )
    run.attempts.append(made)
    # **Announced here rather than in `play`, because `play` is not the only
    # driver.** `dm.py` runs its own loop over `attempt` when a model is
    # choosing, so an emit in `play`'s tail would fire for a scripted
    # challenge and stay silent for a played one -- two answers to one
    # question, which is the shape `#948` already paid for once.
    #
    # The transition needs no `was_over`: this function refuses outright
    # when `run.over` is already true, so reaching the tally above means it
    # was live, and `run.over` now means it ended on *this* attempt.
    if run.done:
        table.world.bus.emit(
            SkillChallengeEnded(scene=run.scene.id, won=run.won)
        )
    return made


def needed_of(threshold: str, standing: int) -> int:
    """How many characters have to beat the DC, for `half` or `one`.

    `half` rounds **up** -- "at least half" of five is three, not two -- and
    is floored at one so a party of none cannot score by rolling nothing.
    """
    if threshold == "one":
        return 1
    return max(1, -(-standing // 2))


def group_attempt(run: Running, table: Table, skill: str) -> Attempt:
    """Everybody rolls one skill; the party scores if enough of them beat it.

    DMG2's group check. A **separate door from `attempt`** rather than a
    parameter on it, because every other move here is per character --
    `attempt` takes a slot, `Table.check` rolls for one index -- and a group
    check has no slot. A slot argument that is ignored is the one-symbol-two-
    needs shape the root `CLAUDE.md` forbids.

    **It refuses a skill the module did not mark**, which is the other half
    of `attempt`'s refusal: without it a chooser could make any primary
    party-wide, which is strictly harder at `half` and strictly easier at
    `one`. Neither is what the module wrote.

    The party scores **one** success or one failure however many dice are
    thrown -- that is what the threshold is for -- so the tally, the cap and
    a carried `pending_bonus` all move exactly as they do for a single
    check.
    """
    skill = skill.lower()
    threshold = run.scene.group_of(skill)

    def refuse(why: str) -> Attempt:
        made = Attempt(slot=-1, cls="the party", skill=skill, band="-",
                       dc=0, counted=why)
        run.attempts.append(made)
        return made

    if run.over:
        return refuse("over")
    if not threshold:
        return refuse("not a group check")
    if _capped(run, skill):
        return refuse("skill capped")

    # The printed DC wins here too. A group check is a separate door from
    # `attempt` and reads the same printed number -- a guard written on one
    # door only would roll the band for whichever skill the module marked
    # `group`, which is the one skill the whole party rolls. #1792.
    printed = run.scene.printed_dc(skill)
    band = PRINTED if printed else tension.band(run.band_now, run.record, BANDS)
    carried = run.pending_bonus
    target = printed or dc_for(run.level, band)
    # Only the standing characters roll, for #808's reason: a character at or
    # below 0 hit points is not participating in the scene.
    rolling = [i for i, sheet in enumerate(table.party.sheets)
               if sheet.hp is None or sheet.hp > 0]
    need = needed_of(threshold, len(rolling))
    beat = sum(
        1 for i in rolling
        if table.check(i, skill, target - carried if carried else target).total
        + carried >= target
    )
    success = beat >= need

    run.primaries += 1
    run.pending_bonus = 0
    spent = ""
    if success:
        spent = _scored(run, Attempt(
            slot=-1, cls="the party", skill=skill, band=band, dc=target, rolled_by=len(rolling),
            beat_it=beat, needed=need, success=True, counted="success"), 1)
        run.won_with[skill] = run.won_with.get(skill, 0) + 1
    else:
        run.failures += 1

    made = Attempt(
        slot=-1, cls="the party", skill=skill, band=band, dc=target,
        carried=carried, success=success,
        rolled_by=len(rolling), beat_it=beat, needed=need, spent=spent,
        counted="success" if success else "failure",
    )
    run.attempts.append(made)
    if run.done:
        table.world.bus.emit(
            SkillChallengeEnded(scene=run.scene.id, won=run.won)
        )
    return made


class Pick(NamedTuple):
    """Who leads the next check, with what, and who helps because they said so."""

    slot: int
    skill: str
    #: Heroes who help whatever their odds, because their player chose it. #1957.
    asked: tuple[int, ...] = ()
    #: Heroes who do not help, because their player did not choose it.
    busy: tuple[int, ...] = ()


#: `(run, table) -> (slot, skill)`, or a `Pick`. `(-1, "")` gives up.
Chooser = Callable[[Running, Table], tuple[int, str] | Pick]


def leading(run: Running, table: Table,
            asked: Collection[int] = ()) -> tuple[int, str]:
    """The default: whoever has the best chance leads, and the rest help.

    **The printed rule for helping says so**: given a choice, the one with the
    highest modifier leads and the others assist. Nobody is made to take a
    turn; the first book did that and its first correction dropped it. A
    rotation was tried here and it made a hero roll what they are worst at,
    which lost two printed challenges 60 times in 60. #1931.

    Deterministic, so a seeded run repeats. Whoever is `asked` to help does not
    lead.
    """
    scoring: list[tuple[float, int, int, str]] = []
    helping: list[tuple[float, int, int, str]] = []
    standing_up = [i for i in range(len(table.eids))
                   if i not in asked and not table.party.sheets[i].down]
    for slot in standing_up:
        options = _options(run, table, slot)
        if options is None:
            # Every primary has given all it can. Say so rather than spin:
            # `play` ends on a refusal it cannot act on.
            return slot, next(iter(run.scene.primary), "")
        for n, (skill, band) in enumerate(options):
            edge = _edge(run, table, slot, skill, band)
            if skill in run.scene.secondary and skill not in run.opened:
                if edge >= _safe_enough(run, skill):
                    helping.append((edge, -slot, -n, skill))
                continue
            edge += expected_help(run, table, slot, skill, asked)
            scoring.append((edge, -slot, -n, skill))
    best = max(scoring, default=None)
    # A failed secondary costs a failure, so one is only worth it when it is
    # safer than the check it would be helping.
    if helping and (best is None or max(helping)[0] > best[0]):
        best = max(helping)
    return (-best[1], best[3]) if best else (-1, "")


def shut(run: Running, skill: str) -> bool:
    """Can a check with `skill` give nothing more?"""
    if skill in run.scene.primary or skill in run.opened:
        return _capped(run, skill)
    return skill in run.spent and not run.scene.trying(skill).rises


def way(run: Running, table: Table, slot: int, led: str = "",
        among: Collection[int] = ()) -> str:
    """Which skill a companion tries when the talk turns to them, or `""`. #2363.

    Only what still counts and comes off at least as often as not: a miss costs the
    party. Whoever is best at it of `among`, the companions, tries it at any odds, or a
    hard one would never be tried. First what nobody has tried, so that they spread
    out; then `led`, the way the player took up last. With nothing worth a roll they
    talk, and help.
    """
    if run.over or table.party.sheets[slot].down:
        return ""
    tried = {a.skill for a in run.attempts if a.rolled}
    good = []
    for n, (skill, band) in enumerate(_options(run, table, slot) or ()):
        main = skill in run.scene.primary or skill in run.opened
        edge = _edge(run, table, slot, skill, band)
        # Where everybody rolls it is as good whoever says it.
        best = main and (run.scene.group_of(skill) or table.modifier(slot, skill) >= max(
            (table.modifier(i, skill) for i in among
             if not table.party.sheets[i].down), default=99))
        if best or edge >= (-10 if main else max(-10, _safe_enough(run, skill))):
            good.append((skill not in tried, skill == led, main, edge, -n, skill))
    return max(good, default=("",))[-1]


def hints(run: Running, table: Table, most: int = 3) -> list[tuple[str, str, list[int]]]:
    """Ways that still count, best first: `(skill, what it is, who is good at it)`. #2363.

    Only what the page lists, in the page's terms, and never one that is used up. Good
    at it is even odds or better; with nobody that good it is whoever is best. One that
    only helps comes after those that count.
    """
    found = []
    for n, tried in enumerate(run.scene.tries):
        skill = tried.skill
        if shut(run, skill) or run.scene.group_of(skill):
            continue
        band = band_of(run, skill)
        odds = {i: table.modifier(i, skill) - target_of(run, skill, band)
                for i in range(len(table.eids)) if not table.party.sheets[i].down}
        if not odds:
            continue
        top = max(odds.values())
        good = sorted((i for i, x in odds.items() if x >= min(top, -10)),
                      key=lambda i: (-odds[i], i))
        main = skill in run.scene.primary or skill in run.opened
        found.append((not main, -top, n, (skill, tried.what, good[:2])))
    return [x[-1] for x in sorted(found, key=lambda x: x[:3])[:most]]


def _safe_enough(run: Running, skill: str) -> int:
    """The margin over the DC below which a secondary is not worth rolling.

    A +2 is worth a tenth of a check and a miss costs a whole failure, so that
    one has to be close to certain. Taking a failure back pays for itself at
    even odds. A bonus on top of one not yet spent is worth nothing, and nor is
    taking back a failure nobody has.
    """
    effect, _ = run.scene.grants_of(skill)
    if effect == "bonus" and run.pending_bonus > 0:
        return 99
    if run.scene.trying(skill).miss:
        return -10
    if effect == "cancel":
        return -10 if run.failures else 99
    return -3 if effect == "bonus" else -6


def hard(run: Running, target: int) -> bool:
    """Is this number nearer the hard one for the level than the moderate one? #2375.

    Pages print their own, and of the ten in one long challenge none reaches the hard
    number. Read strictly, its six advantages could never be used.
    """
    return dc_for(run.level, "hard") - target < target - dc_for(run.level, "moderate")


def sensible(run: Running, _tried: Attempt) -> str:
    """What a party nobody plays does with an advantage: not lose, then win sooner."""
    return BACK if run.failures == run.limit - 1 else TWICE


def _scored(run: Running, tried: Attempt, worth: int) -> str:
    """Put a success on the tally, and what it was made of if it earned a choice. #2375.

    The Rules Compendium's: a success at a hard number may count as two, or take a
    failure away and not count itself. Nobody is asked where it is won already.
    """
    does = KEEP
    if run.advantages and hard(run, tried.dc) and run.successes + worth < run.needs:
        does = (run.asks or sensible)(run, tried)
    if does == BACK and run.failures:
        run.failures -= 1
    else:
        run.successes += worth * (2 if does == TWICE else 1)
        does = TWICE if does == TWICE else ""
    run.advantages -= bool(does)
    return does


def target_of(run: Running, skill: str, band: str) -> int:
    """What a skill has to beat now: the page's number, or the band's."""
    said = run.scene.trying(skill)
    if not said.dc:
        return dc_for(run.level, band)
    used = sum(a.rolled and a.skill == skill.lower() for a in run.attempts)
    return said.dc + said.rises * used


#: The aid another action, from the compendium's own entry: how many may help
#: one check, and what a helper who manages it or botches it does to it.
HELPERS, AID, BOTCH = 4, 2, -1


def _aid_odds(table: Table, slot: int, skill: str) -> tuple[int, int]:
    """`(faces of the die that help, the DC)` for one helper."""
    dc = 10 + table.party.sheets[slot].level // 2
    return max(0, min(20, 21 - dc + table.modifier(slot, skill))), dc


def helpers_for(run: Running, table: Table, slot: int, skill: str,
                busy: Collection[int] = (),
                asked: Collection[int] = ()) -> tuple[int, ...]:
    """Who helps with this check. #1931.

    **Only a hero with even odds or better.** A botch takes one off, so a hero
    who is bad at the skill makes it worse by joining in. `busy` is whoever is
    doing something else: helping is what a character does, not a gift. `asked`
    is whoever's player chose to help: they come first, and at any odds.
    """
    if run.scene.group_of(skill):
        return ()
    able = [(i not in asked, -_aid_odds(table, i, skill)[0], i)
            for i in range(len(table.eids))
            if i != slot and i not in busy and not table.party.sheets[i].down]
    return tuple(i for unasked, odds, i in sorted(able)[:HELPERS]
                 if -odds >= 10 or not unasked)


def expected_help(run: Running, table: Table, slot: int, skill: str,
                  asked: Collection[int] = ()) -> float:
    """What the party's help is worth to this check, on average."""
    return sum((AID - BOTCH) * _aid_odds(table, i, skill)[0] / 20 + BOTCH
               for i in helpers_for(run, table, slot, skill, asked=asked))


@dataclass(frozen=True)
class Offer:
    """One thing a player may have their hero do next. #1957."""

    #: What to hand back to `play` when they choose it.
    pick: Pick
    skill: str
    #: What the hero adds to the die, and what the die has to reach.
    bonus: int
    dc: int
    #: How likely it comes off, from 0 to 1, with everybody's help and a banked
    #: reroll counted in. For helping, how likely the help is to help.
    odds: float
    #: `lead`, `assist` (makes the next check easier, scores nothing),
    #: `together` (the whole party rolls), `help`, or `attack` (no more talk: no
    #: die, and `Scene.attack` says what they do).
    kind: str


def offers(run: Running, table: Table, slot: int) -> list[Offer]:
    """What the hero at `slot` may do next: each open skill, then helping.

    Everything the rules allow, where `_options` is only what is sensible.
    Empty for a hero who is down, and when no skill can count any more: let
    `leading` answer then.
    """
    if run.over or table.party.sheets[slot].down:
        return []
    made = []
    for skill in dict.fromkeys((*run.scene.primary, *sorted(run.opened),
                                *run.scene.secondary)):
        main = skill in run.scene.primary or skill in run.opened
        if (_capped(run, skill) if main else
                skill in run.spent and not run.scene.trying(skill).rises):
            continue
        group = main and bool(run.scene.group_of(skill))
        made.append(Offer(
            Pick(slot, skill), skill, table.modifier(slot, skill),
            faced(run, skill)[1], _odds(run, table, slot, skill),
            "together" if group else "lead" if main else "assist"))
    lead, skill = leading(run, table, (slot,)) if made else (-1, "")
    if any(o.skill == skill and o.kind != "together" for o in made) and lead >= 0:
        faces, dc = _aid_odds(table, slot, skill)
        made.append(Offer(Pick(lead, skill, (slot,)), skill,
                          table.modifier(slot, skill), dc, faces / 20, "help"))
    if made and run.scene.attack:
        made.append(Offer(Pick(slot, ATTACK), ATTACK, 0, 0, 1.0, ATTACK))
    return made


def _edge(run: Running, table: Table, slot: int, skill: str, band: str) -> float:
    """How far over the number this hero is, before the die. Where everybody rolls, what
    one hero would need to do as well as they all do together. #2632."""
    need = target_of(run, skill, band)
    main = skill in run.scene.primary or skill in run.opened
    if main and run.scene.group_of(skill):
        return 20 * _all_together(run, table, skill, need) - 21
    return table.modifier(slot, skill) - need


def _alone(table: Table, who: int, skill: str, need: int) -> float:
    return max(0, min(20, 21 - need + table.modifier(who, skill))) / 20


def _all_together(run: Running, table: Table, skill: str, need: int) -> float:
    """How likely enough of the party is to beat `need`."""
    rolling = [i for i, s in enumerate(table.party.sheets) if not s.down]
    beat = [1.0]
    for i in rolling:
        p = _alone(table, i, skill, need)
        beat = [a * (1 - p) + b * p for a, b in zip([*beat, 0.0], [0.0, *beat], strict=True)]
    return sum(beat[needed_of(run.scene.group_of(skill), len(rolling)):])


def _odds(run: Running, table: Table, slot: int, skill: str) -> float:
    """How likely this check is to come off, worked out and not sampled."""
    main = skill in run.scene.primary or skill in run.opened
    need = faced(run, skill)[1] - (run.pending_bonus if main else 0)

    if main and run.scene.group_of(skill):
        return _all_together(run, table, skill, need)
    aid = [_aid_odds(table, i, skill)[0] / 20
           for i in helpers_for(run, table, slot, skill)]
    total = 0.0
    for went in product((True, False), repeat=len(aid)):
        chance, lift = 1.0, 0
        for ok, p in zip(went, aid, strict=True):
            chance *= p if ok else 1 - p
            lift += AID if ok else BOTCH
        p = _alone(table, slot, skill, need - lift)
        total += chance * (1 - (1 - p) ** 2 if main and run.rerolls else p)
    return total


def _options(
    run: Running, table: Table, slot: int,
) -> list[tuple[str, str]] | None:
    """What this character could roll, as `(skill, band)` pairs.

    `None` -- distinct from empty -- means **every primary has given all it
    can**, which `leading` answers differently from "nothing to roll":
    one is a challenge that has run out of scoring moves and the other is a
    character with nothing to offer.

    Shared by `leading` and `in_combat_pick`, and extraction
    rather than a second copy is the point: the cap rule and the
    assist-gate below are each one printed rule with one measurement
    behind them, and two readers of one rule is what lets them drift
    (`#1014` is this tree's worked case). #922.
    """
    # **A capped skill is not an option.** The chooser would otherwise
    # keep naming one that can no longer count, burning `play`'s attempt
    # limit without progressing -- measured at 33 refusals in one
    # challenge, which turned a win into a loss. A cap that makes the
    # default chooser spin is a cap that broke the challenge. #984.
    options: list[tuple[str, str]] = [
        (s, run.band_now) for s in run.scene.primary
        if (not (cap := run.scene.cap_for(s))
            or run.won_with.get(s, 0) < cap) and not _shut(run, s)
    ]
    if not options:
        return None
    # **No second secondary while a +2 is already banked.** The bonus is spent
    # by the next primary check and does not stack, so a chooser that takes the
    # easy roll whenever it has the best margin opens by burning every
    # secondary it has for one usable +2 -- measured, three assists rolled and
    # two thrown away, in two of the first three seeds. The gate applies
    # always now: the `success` reading, under which there was nothing to
    # waste, is retired.
    #
    # **Unless this character has nothing to offer on a primary.** The gate
    # above, applied flatly, forced a wizard to roll athletics at -3 rather
    # than help from the side, which is neither good play nor what the printed
    # rule wants from "everybody participates".
    hopeless = all(
        table.modifier(slot, s) < target_of(run, s, run.band_now) - 10
        for s in run.scene.primary
    ) if run.scene.primary else True
    may_assist = run.pending_bonus <= 0 or hopeless
    if may_assist:
        options += [(s, "easy") for s in run.scene.secondary
                    if s not in run.spent or run.scene.trying(s).rises]
    return options


def _best(
    run: Running, table: Table, slot: int, options: list[tuple[str, str]],
) -> str:
    """The option this character should take, by margin over the DC."""

    def margin(pair: tuple[str, str]) -> tuple[int, int, int]:
        skill, band = pair
        edge = table.modifier(slot, skill) - target_of(run, skill, band)
        # Primaries first on a tie: they are what the challenge counts, and a
        # secondary only ever assists. Without this the chooser spends its
        # secondaries early for a +2 it may never get to use.
        return (edge, 1 if skill in run.scene.primary else 0, -options.index(pair))

    return max(options, key=margin)[0]


def in_combat_pick(
    run: Running, table: Table, slot: int, affordable: frozenset[str],
    spent: Collection[str] = (),
) -> str:
    """Which skill this character tries **on its own turn**, or `""`. `#922`.

    The difference from `leading` is the whole of why it is a separate
    function: in a fight the character is **not chosen**, the initiative
    order chose them, so this takes a slot rather than returning one. What
    it does choose is the skill, by the same ranking, over the options this
    character can actually pay for.

    `affordable` is the set of `module.IN_COMBAT_ACTIONS` words this
    creature's budget can still cover this turn -- asked of the encounter by
    the caller, because this module knows nothing about a board. `spent` is
    the skills with nothing left to work on.

    Returns `""` for every ordinary reason: the slot is not a character in
    the challenge, the challenge has no scoring moves left, this character
    has nothing to offer, or nothing it could roll is affordable.
    """
    if slot < 0 or slot >= len(table.eids) or table.party.sheets[slot].down:
        return ""
    options = _options(run, table, slot)
    if not options:
        return ""
    payable = [
        pair for pair in options
        if run.scene.action_for(pair[0]) in affordable and pair[0] not in spent
    ]
    if not payable:
        return ""
    return _best(run, table, slot, payable)


def play(
    scene: Scene, table: Table, *, party_level: int = 1,
    choose: Chooser | None = None, limit: int = 40,
    record: list[str] | None = None, behind: int = 0, extra: int = 0,
    after: Callable[[Running], None] = lambda _run: None,
) -> Running:
    """Run a whole challenge and return the finished tally.

    `after` is called once before the first check and again after each one.

    `limit` is a backstop against a chooser that keeps naming refused skills --
    a model can do that, and a loop that never ends is a worse failure than a
    challenge that stops early. Hitting it is the caller's to report rather
    than swallow.
    """
    run = open_challenge(scene, party_level=party_level,
                         record=record, behind=behind, extra=extra)
    after(run)
    return play_out(run, table, choose=choose, limit=limit, after=after)


def play_out(
    run: Running, table: Table, *, choose: Chooser | None = None, limit: int = 40,
    after: Callable[[Running], None] = lambda _run: None,
) -> Running:
    """Go on with a challenge from where it stands until its tally ends it."""
    picker = choose or leading
    scene = run.scene
    for _ in range(limit):
        if run.over or no_way_left(run):
            break
        pick = Pick(*picker(run, table))
        if pick.skill == ATTACK and scene.attack:
            run.attacked = True
            break
        if pick.slot < 0 or not pick.skill:
            break
        resolve(run, table, *pick[:2], busy=pick.busy, asked=pick.asked)
        after(run)
    return run


def resolve(run: Running, table: Table, slot: int, skill: str,
            busy: Collection[int] = (), asked: Collection[int] = (),
            *, allow: bool = False) -> Attempt:
    """Score one named skill, routing a group check to the group door.

    **The router, so there is one of it.** `play` did this inline and
    `#932`'s beat loop needs the identical routing -- two copies would be
    two rulebooks, and the thing they would disagree about is exactly what
    `attempt`'s own refusals exist to catch: a group skill through the
    per-character door is a roll that looks like a success and was scored
    by the wrong rule.

    **The caller routes, not the chooser.** A group check has no slot, so
    making the chooser express one would need a sentinel beside its
    `(-1, "")` give-up and would make `dm.py`'s model loop learn a new
    shape. Asking the scene after the skill is named keeps every chooser --
    including the model's -- exactly as it is.
    """
    if run.scene.group_of(skill):
        return group_attempt(run, table, skill)
    return attempt(run, table, slot, skill,
                   helpers_for(run, table, slot, skill, busy, asked), allow=allow)
