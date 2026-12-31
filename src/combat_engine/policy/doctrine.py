"""A policy that scores the three things `docs/AI_DOCTRINE.md` actually asks for.

`policy.features` gives **58** features and `policy.WEIGHTS` prices **35** of them,
and every one is an action kind, a hit chance or a count of targets. Nothing there can say
**where a square is good**, **how dangerous a creature is**, or **whether a heal is
worth casting** -- which is most of what the doctrine is about. This module adds those,
and holds the policy that weighs them.

**Both figures said 44 and 37 and were measured wrong in the direction that
flatters.** Counted off `f["..."]` in `policy.features` and off `WEIGHTS`
itself: 58 features, 35 of them priced, so **23 are computed and not
weighted** -- most deliberately (`hit_chance` and `expected_hits` are
rescaled by `expected_vs`; the `usage_*` and `allies_*` families are read by
`scorecard` counters), and `is_run` because `run_penalty` prices running
instead (`#683`). Three weights name no `policy.features` key at all --
`inert_wastes_action`, `run_penalty`, `shoved_from_prey` -- because this
module produces them. Recompute rather than quote: both numbers move
whenever a feature or a weight lands.

**There is one policy, and this is it.** It began as a second one beside
`LinearPolicy` so that an A/B could attribute a regression -- "forty-five interacting
hand-set numbers cannot be moved one at a time" was the argument, and it was mine. The
A/B turned out to be the wrong instrument: both sides of the board run the same policy,
so an improvement helps the monsters as much as the party and largely cancels in the
win rate. Measured twice on fresh seeds, the gap never survived Holm while the tactical
counts moved hard.

So `LinearPolicy` is retired and the two weight tables are **one table of 52**.
Attribution comes from `scripts/scorecard.py` -- per-side tactical counts against a
committed baseline -- and from `scripts/doctrine.py`, which reports what each weight
fired on and what it contributed to the action actually chosen. That is finer-grained
than an A/B was, which is why the original objection no longer holds.

## Where it stands, measured

**80 fights a cell, seeds 201-280** -- fresh seeds again, and the only run that
measures the code as it now stands: the five fixes in 255859d landed after the
previous run, so the two cannot be pooled and the earlier figures do not carry
forward. Both sides run the same policy, `--draw scored`.

| | level 5 linear | level 5 doctrine | level 10 linear | level 10 doctrine |
|---|---|---|---|---|
| wins of 80 | 57 (71%) | 62 (78%) | 56 (70%) | 68 (85%) |
| exact p | | 0.469 | | 0.036 |
| under Holm | | keep null | | **keep null** |
| median rounds | 7.5 | 8.0 | 12.0 | **10.0** |
| party hit rate | 63% | 61% | 62% | 61% |
| **party provoked / fight** | 3.8 | **2.2** | 4.4 | **3.7** |

**Neither win-rate comparison survives correction, and the previous run's
`p = 0.000066` did not replicate.** That figure was measured on seeds 121-200 and on
different code; here level 10 comes to p = 0.036 against a Holm threshold of 0.025.
The direction has been positive in both runs at both levels, which is worth
something, but **this policy has not been shown to beat `LinearPolicy` on win rate
at the bar this instrument sets.** Said plainly because the earlier number was
reported as a win and reporting only the better of two runs is the forking path the
instrument's docstring warns about.

Part of the reason is that the baseline moved: `LinearPolicy` won 47 and 49 of 80 on
the old seeds and 56 and 57 here, so these fights are easier for the party and there
is less room above them.

**What did replicate, and it is the measure to read at this sample size,** is
provocations -- thousands of events rather than one outcome a fight:

    party opportunity attacks conceded, level 5     304 -> 174   (-43%)
    party opportunity attacks conceded, level 10    352 -> 293   (-17%)
    the worst single offender at level 5, p13970     99 ->  55

That is what the five fixes in 255859d were aimed at and it moved hard. Median
rounds also came down from 12 to 10 at level 10, toward #217's 7-8 target, while
level 5 sits at 8.0 either side.

### What the balance looks like now, which is the thing to worry about

40 fresh seeds a level, one policy both sides, after everything above:

    level   wins    rate   median rounds
      1    40/40    100%        3.0
      5    36/40     90%        6.0
     10    35/40     88%        9.0

**The party wins about nine in ten above level 1, and neither median is inside #217's
7-8.** Camille's reason for abandoning the A/B was that both sides run the same policy
so an improvement cancels -- right about the measurement, wrong about the outcome,
because the defects were nearly all ones only a character could suffer: 231 inert rows
chosen against the monsters' 0, 54 idle melee turns against 7. Fixing a shared scorer
helped one side. Filed as #267; it is a balance question, not a scoring one.

And none of it means the policy plays well. The scorecard still reads 169-178 inert
choices a run, 41 idle melee turns at level 10, and 18% of decisions settled by a tie.
It is winning 90% while still playing badly.

### Pruning the destinations, which is where a turn's cost was

Camille's suggestion, and it is worth as much for the quality of play as for the
speed. `actions.legal` offers every reachable square -- measured, **210 of a
creature's 226 options are a `move` or a `run`** -- and scoring all of them came to
15,760 evaluations for one fight. `worth_standing` applies the rule: a creature that
fights in melee wants to end adjacent to something, one that does not wants to be
out of reach but in range, and approaching is considered only when neither is
available. 15,760 -> **2,623** scored actions, and "moved away" provocations fell
from 71 to 41 at level 5.

A caution about the timings quoted anywhere near this: an earlier note in this
docstring had one fight at 25 seconds against `LinearPolicy`'s 13, and that
comparison was **measured while an 80-seed run was saturating the machine**. Both
were about 2.5 seconds idle. The call counts are the figures to trust, being immune
to what else is running: memoising the board facts took one fight from 128M function
calls to 62M, with `query.enemies` going from 226,472 calls to 31,857.

### The flanking terms were added after that table and did not improve it

Camille asked whether creatures try to get into a flank at all, and whether anyone
sets one up for an ally. Measured over 20 fights at level 5, party attacks made
while flanking:

    LinearPolicy    6.7%
    DoctrinePolicy  8.5%

So yes, and weakly. Two findings came out of asking.

**`takes_flank` was paying for standing in a flank, not moving into one.** `dest`
falls back to the square the creature already occupies, so every action taken from a
flanking square collected it -- and the commonest chosen action it fired on was
**`end`, 116 times against `move`'s 30**. A bonus for passing the turn, in the term
meant to buy aggression. It is now scored only on a move *into* a flank and on an
attack against a creature already flanked, which is the roll the +2 applies to.

**`sets_up_flank` is new and has not earned its weight.** It implements the
`AI_DOCTRINE.md` line "setting up a flank ... is nearly as good as flanking", which
nothing read. It fires -- 43 chosen actions over 4 fights -- and on the 40 held-out
seeds it moved the win rate *down*, 30 of 40 to 27 at level 5 and 33 to 32 at level
10. Both differences are well inside noise, so it is kept at a low weight on
doctrine grounds rather than on evidence, and it is the first thing to re-examine
when the weights are re-fitted.

## What is scored, and what each rests on

**Threat removal**, and hit points are part of it rather than beside it. A
creature's threat is `threat.threat` -- its best-case damage over three rounds, as
a share of the health it is aimed at -- and an action removes the fraction of that
threat matching the fraction of the creature's remaining hit points it takes off.
So a killing blow removes all of it and half its hit points removes half, without
"kill" needing to be a separate idea. This is what should make a striker finish a
bloodied enemy rather than open on a fresh one.

**Conditions do not enter this term at all, and `threat.CONDITION_THREAT` is read
by nothing.** An earlier version of this paragraph said they entered "through"
that table, which was false: the table exists, every entry is 0.0 by instruction,
and no code path consults it. That is precisely the "weight nothing consults"
failure the root `CLAUDE.md` calls this component's commonest, written into the
module whose docstring cites it. Recorded here rather than quietly corrected.

Wiring it needs a signal that does not exist yet. **No `Power` header declares the
conditions a row applies** -- there is no such field, so `immobilized` is knowable
only by running the body. The clean way is the scratch board `threat.board` already
builds: run the row there and collect `ConditionApplied`, which carries the
condition *and* its duration. See #263, and the four things that have to be settled
before numbers go into the table.

*What this axis is not.* `notes/DOCTRINE.md` §1 is that threat has two axes which
pull against each other -- *reduction* and *redirection* -- and that a defender
immobilising the enemy already beside it removes almost no damage and has done its
job perfectly. Only reduction is here. A defender scored on reduction alone plays
like a striker, and that is a known hole rather than an oversight.

**Position.** Evaluated at the square an action would leave the creature in, which
is why the flanking terms use `Grid.flanks` and `Grid.cover` -- both take squares
rather than creatures, so a *hypothetical* destination can be priced without
moving anybody. Moving a creature to find out would emit `EnterSquare`, refresh
the zones, and possibly set off whatever is standing in them.

Hostile terrain is approximated by **a zone an enemy owns**, because a `Zone`
records `owner`, `squares`, `difficult` and `blocks_sight` and does *not* record
that it deals damage -- the damage lives in the row's own watcher. So "this square
hurts" is not answerable today and "this square belongs to the enemy" is.

**What a move costs and what it buys, in the same currency.** Camille's
correction, and the most load-bearing thing here. `LinearPolicy` charges a flat
-5.0 for provoking, which cannot tell a brute's free swing from a minion's; and it
has nothing at all to say for the other side of the trade. So:

* `threat_conceded` is the expected damage of the opportunity attacks actually
  handed over, as a share of my own side's health -- "if the expected damage is 10
  out of 100 total party hp, that's quite significant";
* `reach_gained` is the difference between the best attack available from the
  destination and the best available without moving, as a share of theirs. A close
  blast that would catch the whole enemy party is worth a free swing against you,
  and no constant can express that.

Both *modulate* `policy.features`'s flat `provokes_now` and `provokes_avoidably`
rather than replacing them -- see `threat_conceded`'s weight for why that was
measured rather than assumed.

**Healing.** Two separate problems, and the first *was* why healing scored
badly: friendly fire and a heal are the same shape to the scorer, because a
heal targets allies on purpose.

**The term that did it is gone and this paragraph used to name it as live.**
It named `allies_caught` and a negative constant as *"the term that stops a
wizard dropping a burst on its own party"*. The figure is deliberately not
repeated here: a number beside a dead name is exactly what a later reader
copies when sizing a new term, which is how this misled `#266`. `81e89b30`
retired it into the signed `hp_swing`
loop -- *"catching an ally now costs exactly what catching an enemy earns,
measured the same way, so there is no deterrent constant to outbid"* -- so
`weights.get("allies_caught")` is `None` and the feature is multiplied by
zero. The counter still works and `scorecard` still reads it; the weight
does not exist. #1110. `heals` identifies a healing row by reading its body
for `c.heal`, `c.surge` or `c.temp_hp`, the same way `chargen._pays_off_through`
reads a body for `c.<ability>_mod` and for the same stated reason -- no header
field says so. `score` then clears `allies_caught` for such a row.

The second is that a heal is worth what it *restores*: the hit points the target is
actually missing, as a share of the **party's** pool. Healing 20 onto an ally five
below full is worth five, and healing anybody at full hit points is worth nothing.
Against the party pool rather than the target's own maximum, so that a heal and a
kill are weighed against the same thing -- which is the point of a single currency
and is what `SHARE` below is.
"""

from __future__ import annotations

import inspect
import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import pairwise
from typing import Any

from combat_engine.engine.actions import (
    FIRST_AID_SAVE_DC,
    FIRST_AID_WIND_DC,
    STABILISE_DC,
    Action,
)
from combat_engine.engine.components import (
    Barrier,
    Budget,
    Health,
    Movement,
    Position,
    Powers,
    Side,
    Stats,
    Trap,
)
from combat_engine.engine.dsl import (
    candidates,
    get,
    keywords_of,
    not_refused,
    pick_targets,
    provokes_for,
)
from combat_engine.engine.durations import When
from combat_engine.engine.events import Event, OpportunityWindow
from combat_engine.engine.grid import distance, spread
from combat_engine.engine.movement import _SAFE, standing_at
from combat_engine.engine.query import (
    alive,
    allies,
    bloodied,
    can_answer,
    creatures,
    distance_between,
    enemies,
    flanked_by,
    flankers,
    granted_actions,
    hidden_from,
    is_,
    kinds_of,
    notices,
    revealed,
    speed,
    squares,
    surge_value,
)
from combat_engine.engine.turns import Encounter
from combat_engine.engine.types import ActionType, Condition, Keyword, Relation, Team, Usage

from . import (
    WEIGHTS,
    Memory,
    _allies_of,
    _is_down,
    _is_square,
    _opportunity_options,
    _square,
    features,
    spending,
)
from . import threat as T
from .around import climbs_in, detours, extra, gates_against, saved_by, walled_off
from .bidden import COUNTS, TURNS_ROUND, WALKS_IN, chooser, counted_in, master_of

#: The doctrine half of the weight table. Merged with `policy.WEIGHTS`'s 37 into the
#: one dict the policy carries; kept separate here so `scripts/doctrine.py` can report
#: on these terms specifically, and because they share one currency and the others do
#: not.
#:
#: **Five of these are one currency and share one weight.** `threat_removed`,
#: `threat_conceded`, `reach_gained` and `healing_given` are each a *share of a
#: side's whole health pool*, so `SHARE` is the exchange rate between "a fraction
#: of a team's health" and a score, and it is deliberately the same number for all
#: of them. Mixing currencies is what went wrong first: the flat terms below were
#: set at 1.5 to 3.0 while a typical share-term came to 0.05, so a +2.5 for
#: flanking outbid the whole threat model and the policy chased flanks into free
#: hits -- 162 opportunity attacks over 20 fights against `LinearPolicy`'s 53.
#:
#: So the flat terms are priced *relative to* a share. A +2 to hit is worth about
#: a tenth of one attack's damage, and one attack is a few percent of a pool, so a
#: flank is worth a few hundredths of a share -- which is where these now sit.
#:
#: **Re-fitted from 75 to 15 when the currency got bigger.** `potential` now counts
#: what an area row catches and measures against real targets, so a creature's
#: three-round threat went from a fraction of the party pool to a large share of it
#: -- and `threat_removed`'s mean contribution to the chosen action went from 9.43 to
#: 27.57 at the old weight. That is three times the -9.0 below, which is the one
#: thing the inequality says it must stay under. 15 puts it near 5.5.
#:
#: **The inequality, which is what sets this rather than taste.** `LinearPolicy`
#: charges -9.0 for a
#: ranged attack made from inside melee when a shift was available (-5.0 plus
#: -4.0), and that penalty is load-bearing: it is what stopped the party walking
#: into free hits. Two things have to hold at once. A single attack's
#: `threat_removed` must stay *well under* 9.0 or it re-breaks that (at 75 it comes
#: to about 1.8, which is `hit_chance`'s own contribution). And a genuinely good
#: repositioning -- a close blast that catches three enemies instead of one, about
#: 0.12 of the enemy pool -- must be able to *reach* 9.0, or the case Camille
#: raised could never fire. 75 is the smallest round number satisfying both.
#:
#: **One number does not currently serve every level, and the reason is not the
#: currency.** Measured, mean contribution to the actions actually chosen:
#:
#:     term              level 1   level 5
#:     reach_gained        49.6       1.7
#:     threat_removed      11.4       1.2
#:
#: The first reading of that was that a share of a health pool is not level-stable.
#: It was wrong, and checking the characters was what showed it: levelling
#: *replaced* a character's rows instead of adding to them, so a level-5 wizard
#: held **no attack-declaring rows at all** and a level-10 rogue none either. That
#: was #244, a chargen bug rather than a property of the scale, and it is fixed --
#: attack rows known, before -> after:
#:
#:     wizard   L1  4 -> 4     L5  0 -> 5     L10  0 -> 7
#:     rogue    L1  4 -> 4     L5  1 -> 6     L10  0 -> 8
#:     fighter  L1  6 -> 6     L5  3 -> 8     L10  2 -> 10
#:
#: With that fixed the raw figure is roughly level-stable -- 20.6, 39.4 and 31.1
#: hit points of best case over 3 rounds for the fighter at levels 1, 5 and 10,
#: where it used to fall 48.7, 14.9, 6.7. So `SHARE` is still fitted on level-5
#: numbers that have now moved, and the weights above want re-measuring.
#:
#: The currency is expected to hold. At higher levels hit-point removal simply
#: takes more rounds, which is also why control ought to matter *more* there -- it
#: removes threat at once where damage removes it over time. `CONDITION_THREAT` is
#: where that gets expressed and it is still zeros (#263).
SHARE = 15.0

DOCTRINE: dict[str, float] = {
    # The headline. A share of one side's whole health pool is a small number --
    # a level-5 monster's best three rounds come to 4-13% of the party -- so the
    # weight has to be sizeable for the term to mean anything beside `hit_chance`
    # at 3.0.
    #
    # **Measured down from 60.0, which was too large by three times.** At 60 the
    # term contributed a mean of 7.79 to the actions actually chosen, against a
    # -5.0 penalty for provoking and -4.0 for provoking avoidably -- so the
    # scorer would walk into a free hit to reach whichever enemy it had decided
    # was dangerous. Over 40 seeded fights at level 5 the party provoked 199
    # opportunity attacks against `LinearPolicy`'s 116, for no gain in win rate
    # and a slightly *lower* hit rate. 20.0 puts its mean contribution near
    # `hit_chance`'s, which is where a tiebreaker between attacks belongs.
    # **Replaced by `hp_swing`, which is the same idea in hit points.** #314.
    # `threat_removed` divided by `T.capacity`, so it was a share of the enemy
    # side's threat-weighted durability -- and six other terms divided by three
    # *different* denominators, so "one currency, one weight" was never true.
    # Measured, the constants it competed against were 90.2% of all weighted
    # magnitude and `hit_chance` + `expected_hits` re-applied the hit chance
    # `expected_vs` already contains, outweighing it 3.1 to 1.
    #
    # `hp_swing` is weight **1.0** because the feature is already the answer: hit
    # points of advantage this action creates, enemies positive and our own side
    # negative. Nothing to convert, so nothing to fit, so no `SHARE`.
    "hp_swing": 1.0,
    # The cost of spending a daily, in hit points, beyond what the row does. See
    # `reserved`: scaled by the row's own worth, by how much of the day is left, and by
    # whether this fight still needs it. Replaces `usage_daily` -3.0, `usage_encounter`
    # -0.5 and the untabled `+6.0`-while-desperate bonus in `weigh`.
    "reserve_cost": -1.0,
    # Reporting only, at 0.0. `scripts/scorecard.py` reads this through `explain`,
    # which filters to this table, so deleting the key would take its counter to
    # zero with nothing raising. The quantity itself is inside `hp_swing` now --
    # the actor is just another creature in the signed loop -- and paying for it
    # twice is what a leftover weight here would do.
    "self_harm": 0.0,
    # **What a condition buys the party, which was worth exactly nothing.** A -2
    # to a target's AC, or anything that makes it grant combat advantage, raises
    # every attack the party makes at it. Same currency as the three above -- a
    # share of a health pool -- but the *enemy's* pool, because it is our damage
    # going up rather than theirs coming down.
    # Folded into `hp_swing` via `T.enabled`, which already answers in hit points
    # and already sums the output of everyone *not* on the target's team -- so the
    # same call prices the party's gain against an enemy and the enemy's gain
    # against one of ours, which is how handing an ally combat advantage against
    # itself came to cost something.
    "party_enabled": 0.0,
    # **What provoking actually costs, on top of the flat penalty rather than
    # instead of it.** Camille's point is that -5.0 cannot distinguish a brute's
    # free swing from a minion's, and this is what does -- the expected damage of
    # the swings actually conceded, as a share of my side's health.
    #
    # It *modulates* `policy.features`'s `provokes_now` and `provokes_avoidably`
    # rather than replacing them, and that was measured rather than chosen:
    # switching those two off and leaving this in its place dropped the cost of
    # provoking from -9.0 to about -0.8, and the party went from 53 opportunity
    # attacks over 20 fights at level 5 to 140. The flat pair is a calibrated
    # baseline; this is the part that varies with who is swinging.
    # Hit points of my own output put at risk, so weight 1.0 like `hp_swing`.
    # Negative is carried in the sign of nothing -- `conceded` returns a positive
    # cost, so the weight is what makes it a cost.
    "threat_conceded": -1.0,
    # Combat advantage handed out by running, per enemy that gains it. #314.
    # Same units, and `conceded * 0.1` stands in for "+2 faces on every swing at
    # me" rather than converting the faces properly the way `T.enabled` does. The
    # one approximation left in this family; it wants the `enabled` treatment.
    "ca_conceded": -1.0,
    # And what the move *buys*. Camille's rule: the OA is worth paying when the
    # square on the far side of it is worth more than the swing costs -- getting
    # a close blast onto the whole enemy party being the case that makes it
    # obvious. Same weight as the two above, because it is the same currency.
    # Hit points the best row from there would deal, minus the same from here. 1.0
    # like the rest, now that `best_from` answers in hit points.
    #
    # **Still a difference of baselines, which is its known flaw.** It cannot
    # express "avoid this", only "anywhere but here" -- netting friendly fire into
    # it once made friendly fire worse, 20 to 25, and was reverted. #293 is where
    # a real lookahead replaces it.
    "reach_gained": 1.0,
    # **Standing in your own blast.** `policy.features` excludes the caster from
    # `allies_caught` -- `t != actor` -- which it does so that a `target=SELF` buff
    # is not read as friendly fire, and which makes catching *yourself* in your own
    # area attack completely free. Two reviewers of a level-10 sweep found the same
    # wizard doing it for seven rounds and dying of it. Priced against its own hit
    # points, exactly like `threat_conceded`.
    # **A buff that is already on you.** Re-applying it adds nothing and costs the
    # action. `policy.features` has `swaps_stance` for the `STANCE`-tagged case and
    # nothing for the rest, so a defender spent three consecutive rounds re-casting
    # the same inert self-buff while the party fought without it.
    "already_on": -4.0,
    # **An inert row that costs a move or a standard.** Zeroing `is_power` stops such
    # a row outbidding something useful and does not stop it outbidding `end` at
    # -2.10, so it was still chosen -- and the action it spends is the one the
    # creature needed to reposition. Measured across 24 fights: of 354 inert choices,
    # **243 cost a minor, 48 a free, 62 a move and 1 a standard**.
    #
    # Only the last two are priced here. A minor or free spent on nothing leaves the
    # standard and the move intact, so beating `end` with one is **correct** -- the
    # turn continues and the creature chooses again. That is why this is not simply a
    # penalty on `inert`: 291 of the 354 are not the bug.
    #
    # Sized to clear `end` (-2.10) from above with the whole family in tow. The
    # runner-up to one of these is another of these 54 times in 62 -- four rows of one
    # family scoring identically to two decimals -- so a penalty that only unseats the
    # winner promotes its twin and changes nothing. #264.
    "inert_costs_turn": -6.0,
    # Flanking is +2 to hit for two creatures rather than one, and the guides
    # treat setting one up as a striker's ordinary business.
    "takes_flank": 0.6,
    # "Nearly as good as flanking", per `AI_DOCTRINE.md`, so a little under
    # `takes_flank` -- it is a flank an ally still has to spend a move to take,
    # and the enemy moves in between.
    "sets_up_flank": 0.4,
    # Being flanked is the same +2 handed to two enemies. `AI_DOCTRINE.md` lists
    # it under bad squares in as many words.
    "becomes_flanked": -0.8,
    # Cover is a -2 on everything aimed at you, for as long as you stand there.
    # **Signed**, not a flag: the value is the change in cover, so the same
    # weight prices losing cover as a cost. Named for the delta it is.
    "cover_change": 0.4,
    # A zone an enemy put down. Not known to deal damage -- see the module
    # docstring -- so priced as suspicion rather than as a hit.
    "into_enemy_zone": -0.6,
    # Difficult going costs a square of movement, which is small and real.
    "into_difficult": -0.2,
    # **A found, armed trap in the destination square.** The value is the
    # trap's printed damage through `threat.risked` -- hit points of this
    # creature's own output put at risk -- so the weight is the sign and the
    # scale, not the price. 1.0 for the same reason `threat_conceded` is:
    # the figure already means something, and a multiplier other than one
    # would be a second opinion about a number that is derived. #981.
    "into_hazard": -1.0,
    # **Cancels `policy.features`' flat `is_charge` for a creature that has no
    # melee attack to charge with.** -6.0 against +6.0, exactly, so the charge
    # is left scored on its own damage rather than on a bonus for the kind of
    # action it is.
    #
    # Modulating the flat term rather than replacing it is the house pattern
    # -- `threat_conceded` does the same to `provokes_now`, and the note there
    # says why it was measured rather than assumed.
    #
    # **Exactly cancelling is a choice and the alternative was worse.** Picking
    # some smaller number would be a second hand-set constant arguing with the
    # first; zeroing the sum says the thing that is actually true, which is
    # that "it is a charge" is worth nothing to a creature whose charge swings
    # a melee basic it has no business making. #293.
    "charge_without_melee": -6.0,
    # What a heal puts back, as a share of the **party's** pool -- the same
    # currency as the three above, so mending the fighter and killing the brute
    # are weighed against one another rather than on two different scales.
    # Hit points of a creature's own output restored, so 1.0 like `hp_swing`.
    "healing_given": 1.0,
    # Healing somebody who is not hurt. A separate term from the above rather
    # than a zero in it, so that choosing the wrong target is visibly penalised
    # instead of merely scoring nothing.
    "healing_wasted": -1.0,
    # A heal on a creature that is about to drop is worth more than the hit
    # points say, which is the surge-saturation point in `AI_DOCTRINE.md`.
    "heals_the_dying": 2.0,
    # Hit points a stance adds to its owner's blows over the rounds it has left,
    # less what the one it would end adds. Same currency as `hp_swing`. #1923.
    "stance_gain": 1.0,
    # Hit points as well: what a hold would still do, for a step that ends it. #2592.
    "hold_lost": -1.0,
}

#: The verbs a body calls to put hit points back. `Cast.heal`, `Cast.surge` and
#: `Cast.temp_hp`. Temporary hit points are in because they soak the next blow,
#: which is the same job from the policy's point of view.
_HEAL_VERBS = ("c.heal(", "c.surge(", "c.temp_hp(")

#: The verbs a body calls to *help* an ally without healing it -- a bonus to
#: attack or defence, a resistance, a saving throw. Read for the same reason the
#: healing verbs are: no header field says a row is beneficial.
#:
#: **Found by reading a transcript.** A party-wide +1 to attack scored -15.56 and
#: was never once chosen, because the friendly-fire exemption recognised healing
#: and nothing else -- so `allies_caught` charged -7.0 per ally for handing them a
#: bonus. Free value the scorer read as a mistake.
_HELP_VERBS = ("c.bonus(", "c.resist(", "c.save_bonus(", "c.regeneration(")

#: Answers cached per ref -- reading a body with `inspect.getsource` is far too
#: slow to do once per option per turn.
_HEALS: dict[str, bool] = {}

#: Same, for the helping verbs.
_HELPS: dict[str, bool] = {}

#: The verbs a body calls to take hit points off whoever is standing there.
#: `c.flat` is in because a zone's tick is usually a flat number rather than a
#: rolled one, and `c.ongoing` because an ongoing-damage zone hurts on a delay.
_HARM_VERBS = ("c.damage(", "c.flat(", "c.ongoing(", "c.half_damage(")

#: Same cache, for `hurts`.
_HURTS: dict[str, bool] = {}


def heals(ref: str) -> bool:
    """Does this row put hit points back?

    Read out of the body, because no header field says so. #260 asks for one; it
    is not waited on here. `chargen._pays_off_through` reads a body the same way
    and records the same justification.
    """
    if not ref:
        return False
    got = _HEALS.get(ref)
    if got is not None:
        return got
    declared = get(ref)
    body = getattr(declared, "body", None) if declared is not None else None
    if body is None:
        _HEALS[ref] = False
        return False
    try:
        src = inspect.getsource(body)
    except (OSError, TypeError):
        src = ""
    out = _HEALS[ref] = any(v in src for v in _HEAL_VERBS)
    return out


@cache
def regenerates(ref: str) -> bool:
    """Does this row, no attack, give hit points back turn by turn? Not `heals`: it does
    nothing for one who is down. #2617."""
    p = get(ref) if ref else None
    if p is None or p.body is None or p.attack is not None:
        return False
    try:
        return "c.regeneration(" in inspect.getsource(p.body)
    except (OSError, TypeError):
        return False


def mended(world: Any, actor: int, ref: str, who: int) -> float:
    """The hit points `who` gets back from the regeneration of `ref` before the fight, or
    `who`, is done. None for one who is down, and never more than is missing now. #2617."""
    health = world.get(who, Health)
    if health is None or health.hp <= 0 or not regenerates(ref):
        return 0.0
    hurt, bloodied = T.regains(world, actor, ref)
    rounds = T.rounds_left(world, who)
    # A card may ask for "bloodied", and it takes a while before somebody is.
    over = health.hp - health.max_hp // 2
    first = min(rounds, T.lasts(world, world.need(who, Side).team, over)) if over > 0 else 0.0
    return min(float(health.max_hp - health.hp), hurt * first + bloodied * (rounds - first))


@cache
def own_second_wind(ref: str) -> bool:
    """Is this row the user's own second wind, for less than a main action? #2278."""
    p = get(ref) if ref else None
    if (p is None or p.body is None or p.triggers or p.target.side != "self"
            or p.action not in (ActionType.MINOR, ActionType.FREE)):
        return False
    try:
        text = inspect.getsource(p.body)
    except (OSError, TypeError):
        return False
    return any(said in text for said in (
        "c.second_wind(on=c.me", "c.second_wind()", "_second_wind(c)"))


def cheaper_second_wind(world: Any, encounter: Encounter, actor: int) -> bool:
    """Could it take its second wind now without its main action?"""
    known = world.get(actor, Powers)
    # A grant with a condition has more words after its cost, and is none of these.
    costs = {cost for cost in (ActionType.MINOR, ActionType.FREE, ActionType.MOVE)
             if ("second_wind", cost.value) in granted_actions(world, actor)}
    if known is not None:
        costs |= {get(r).action for r in known.known
                  if own_second_wind(r) and known.available(r)}
    return any(encounter.can_spend(actor, cost) for cost in costs)


def hurts(ref: str) -> bool:
    """Does this row's zone take hit points off anything standing in it?

    **A `Zone` does not record that it deals damage**, so "damaging terrain is a
    bad square" -- which `docs/AI_DOCTRINE.md` asks for -- was answerable only by
    a proxy: is the zone owned by an enemy. That is wrong in both directions. An
    **ally's** fire zone burns just as much and scored nothing, and an enemy zone
    that only blocks sight was priced as though it burned. #261.

    Derived rather than declared, which is that issue's own recommendation: the
    alternative is a `Zone.hurts` field set by hand on every zone-creating row,
    and this costs no content change and catches most of them. Read out of the
    body exactly as `heals` above reads it, and cached for the same reason.

    **The damage is in a watcher, not in the body's straight line** -- a zone
    ticks on `EnterSquare` or at a turn boundary -- so the verb being anywhere in
    the source is the signal. That makes this over-eager by construction: a row
    that damages on its initial hit *and* drops a harmless zone reads as hurting.
    Bounded and the right direction: the term is a small negative on a square, so
    the error is a creature being slightly shy of a zone rather than walking into
    a fire.
    """
    if not ref:
        return False
    got = _HURTS.get(ref)
    if got is not None:
        return got
    declared = get(ref)
    body = getattr(declared, "body", None) if declared is not None else None
    if body is None:
        _HURTS[ref] = False
        return False
    try:
        src = inspect.getsource(body)
    except (OSError, TypeError):
        src = ""
    out = _HURTS[ref] = any(v in src for v in _HARM_VERBS)
    return out


def splashed(world: Any, actor: int, action: Action,
             pushed: bool = False) -> list[tuple[int, float]]:
    """Who near a target of this row could get hurt with it, and by how much. #2430.

    Not for one that takes in everybody in an area: they are targets, and counted so.
    A row that takes only one of them has all it could take here: `splash` picks.
    `pushed` counts whoever the target could be shoved up to, for a burst that goes off
    where it lands. #2518.
    """
    p = get(action.ref) if action.ref else None
    mine = world.get(actor, Side)
    if p is None or mine is None or not action.targets or p.target.everyone:
        return []
    arm = (action.weapon, action.branch) if action.weapon or action.branch else None
    shot = p.reach_of(action.branch).kind in ("ranged", "area_burst")
    found: dict[int, float] = {}
    shove = T.row_push(world, actor, action.ref, arm) if pushed else 0
    for t in action.targets:
        for who in creatures(world):
            theirs = world.get(who, Side)
            # What a blow does to the one who strikes it is not counted yet. #2406.
            if (who in action.targets or theirs is None or (who == actor and not shot)
                    or world.get(who, Position) is None
                    or (gap := distance_between(world, who, t)) > T.SPLASH):
                continue
            hurt = T.splash_at(world, actor, action.ref, _as_measured(world, actor, who),
                               max(1, gap - shove), arm,
                               0 if shot else distance_between(world, who, actor))
            if hurt > 0:
                found[who] = max(found.get(who, 0.0), hurt)
    return sorted(found.items())


def _as_measured(world: Any, actor: int, who: int) -> Team:
    """The side `who` has on a measuring board, where `actor` is a hero."""
    return Team.PC if world.need(who, Side).team is world.need(actor, Side).team else Team.ENEMY


def splash(world: Any, actor: int, action: Action) -> float:
    """What hurting those near its targets is worth: foes for it, friends against. #2518."""
    arm = (action.weapon, action.branch) if action.weapon or action.branch else None
    near, sides = foes(world, actor), {Team.ENEMY: [0.0], Team.PC: [0.0]}
    for who, hurt in splashed(world, actor, action):
        if alive(world, who) and not _is_down(world, who):
            sides[Team.ENEMY if who in near else Team.PC].append(T.risked(world, who, hurt))
    for side, worth in sides.items():
        if len(worth) > 2 and T.takes_one(world, actor, action.ref, side, arm):
            worth[:] = [max(worth)]
    return sum(sides[Team.ENEMY]) - sum(sides[Team.PC])


def _hits_a_downed_ally(world: Any, encounter: Any, actor: int,
                        action: Action) -> bool:
    """Would this action catch an ally who is already at or below 0 hp? #328.

    Reads `policy.features`'s own count rather than walking the targets
    again, so the predicate and the count cannot drift apart.

    **It asks whether the row ATTACKS, not whether it `benefits`, and the
    ruling's own wording is why.** *"should NEVER risk hitting a downed
    PC"* -- a row with no attack line cannot hit anybody, so it risks
    nothing and is never refused however it is aimed. That covers heals and
    buffs without needing to recognise them, which matters because
    `benefits` does not recognise all of them: `replay` diverged on
    `p16415`, a no-attack-line row naming one ally that `benefits` reports
    **False**, and a `benefits`-gated version of this predicate refused it.

    It also gets the opposite case right, which a `benefits` gate had
    backwards: `benefits`' own note records **273 rows with an attack line**
    answering True -- drains and feed-on-what-you-hit riders. Those do
    risk hitting, so a drain aimed at an enemy that catches a downed ally
    is still refused.

    A named function because the chooser is where the refusal has to live
    and a comprehension there could not be asserted on.
    """
    if not action.targets:
        return False
    if not _is_attack(action.ref):
        return False
    # **The real encounter, not `None`.** A first version passed `None`
    # and `features` reaches `encounter.can_spend` for some action
    # kinds, so `replay`, `fight` and `winrate` all died on an
    # `AttributeError` within seconds. The probe had not hit that
    # branch, which is why it ran green on the same code.
    if features(world, encounter, actor, action).get("allies_down_caught", 0.0) > 0.0:
        return True
    # The ruling says bursts. Some of these cards print one round the target, and others say
    # "each creature adjacent to it". Taking those for the same is a reading of it. #2430.
    return any(_is_down(world, who) and alive(world, who) and who not in foes(world, actor)
               for who, _ in splashed(world, actor, action, pushed=True))


def benefits(ref: str) -> bool:
    """Is this row *for* the creatures it targets, rather than against them?

    Heals, and also buffs: a row with **no attack line** whose body hands out a
    bonus, a resistance or a regeneration is helping whoever it names. The
    no-attack-line half matters -- plenty of attacks also lay a bonus on the
    caster, and those are not support.

    **And it did not apply to the healing half, which was the bug.** The
    `heals(ref)` test returned *before* the attack-line guard below, so the
    sentence above described an intention rather than the code: measured
    over the tree, **273 rows with an attack line answered True** -- 157
    monster abilities, 113 character powers and 3 feats, each a drain, a
    bloodied-on-kill rider or a monster that feeds on what it hits.
    `benefits` is read at two sites that decide whether to point a row at a
    friend, so all 273 were priced as support.

    **The effect was latent, not observed, and that is measured too.**
    `scorecard.py` run either side of this one line moves **not one of its
    50 rows**, and `replay verify` is 7 of 7 with no re-record -- so none
    of the 273 was ever actually pointed at a friend in 24 scored fights
    or 7 recorded ones. The fix makes the code match its docstring and
    closes a hole rather than correcting an observed misplay. Said plainly
    because the opposite claim would be the easy one to make.

    `heals` is a **body grep** by design (its own docstring says so, and
    `hurts` calls the same approach "over-eager by construction"), so one
    correct clause in one attack's body was enough to reclassify it. That
    is the trade, not the bug; the bug was the guard sitting below an early
    return. Found by writing `f993`'s "forgo dealing damage to instead gain
    temporary hit points" into `p992` under #550, which put `c.temp_hp(` in
    an attack's body and made it the 274th. #607.
    """
    if not ref:
        return False
    p = get(ref)
    if p is None or p.attack is not None or p.body is None:
        return False
    if heals(ref):
        return True
    got = _HELPS.get(ref)
    if got is None:
        try:
            src = inspect.getsource(p.body)
        except (OSError, TypeError):
            src = ""
        got = _HELPS[ref] = any(v in src for v in _HELP_VERBS)
    return got


#: The per-board memos below are held against the board object itself, and
#: the machinery for that lives in `threat.py`. #1095.
#:
#: **One copy, in the lower module.** `doctrine` imports `threat` and not
#: the other way round, so `threat.memo` is where it can be shared -- and
#: a copy in each would be two copies of one rule, which is the thing this
#: tree keeps paying for. `threat.memo`'s own note has the reasoning and
#: `#907`'s measurement.
#:
#: There were twelve of these between the two modules, all keyed on
#: `id(world)`: four here and **eight in `threat.py`**, which `#1095`'s body
#: named none of. This module's four were fixed first and the close comment
#: said the fault was "unreachable", which was true of these four and not of
#: the eight.
FOES = "foes"
BEST = "best"
COVER = "cover"
TRAPS = "traps"
#: Where each creature can jump to, kept while its menu is weighed. #2555.
LEAPS = "leaps"
CLIMBS = "climbs"
INERT = "inert"


def forget() -> None:
    """Drop every board's memos.

    **No longer required, and kept because five callers call it.** The memos
    live on the board now, so they die with it -- the leak this used to be
    the only defence against is gone by construction rather than by anybody
    remembering. `scripts/winrate.py` and three other instruments still call
    it between fights, and it is still correct to: clearing a board's memo
    mid-process is harmless, since every entry is recomputable.

    **It clears `threat`'s stores too**, because they share one weak map --
    so a consumer that called this and not `threat.clear()` is no longer
    half-protected.
    """
    T.forget_all()


#: Living enemies, per (round, creature). A board fact, and it was being
#: recomputed per candidate action: a profile of one level-5 fight found
#: `query.enemies` called **226,472 times** for 5.2 of 18.6 seconds, with
#: `query.creatures` behind it at 332,776. Nothing about the answer changes between
#: two candidate actions on the same turn.
FOES = "foes"

#: `best_from` per (round, creature, origin). The other half of the same
#: profile: 28,278 calls for 4.7 seconds, and it is asked twice per action for the
#: same two squares over and over.
BEST = "best"

#: Cover from the nearest enemy, per (round, creature, square). 29,798 calls
#: for 3.6 seconds, and `Grid.cover` traces corner to corner each time.
COVER = "cover"
#: The actions with a square that give no opening. **It lists the safe ones**, so a new way
#: of going is dangerous until somebody adds it here. First `movement`'s own, then those
#: where somebody or something else goes, and last those where nobody does. #2390.
NO_OPENING = _SAFE | {
    "move_companion", "move_conjuration", "send", "pull_grabbed", "slide_grabbed",
    "slide_subject", "door", "force_door", "open_lock",
}
#: Who may swing at a creature as it moves, and from where, per (round, creature).
OPENERS = "openers"
# Whether a power has anybody to aim at, and whom a trap reaches, change with a step. #2664.
T.PLACED |= {FOES, BEST, COVER, OPENERS, INERT, TRAPS}

def _round(world: Any) -> int:
    return getattr(world, "round", 0)


def foes(world: Any, actor: int) -> tuple[int, ...]:
    """Enemies of `actor` still standing, memoised for the round.

    Somebody down is nobody to walk to or to aim at (#2205), unless it gets up by
    itself. Not even with nobody standing: the engine ends that fight, or somebody
    is about to get up (#2394).
    """
    store = T.memo(world, FOES)
    key = (_round(world), actor)
    got = store.get(key)
    if got is None:
        got = store[key] = tuple(
            e for e in enemies(world, actor)
            if alive(world, e) and (not _is_down(world, e) or _undying(world, e)))
    return got


def only_the_fallen(world: Any, actor: int, action: Action) -> bool:
    """Is this an attack on nobody but enemies who are down already? #2205."""
    if action.kind not in ("power", "charge", "coup_de_grace"):
        return False
    hit = set(enemies(world, actor)).intersection(action.targets)
    if not hit or not hit.isdisjoint(foes(world, actor)):
        return False
    # Some rows swing inside their body and declare no attack, so the damage is asked.
    return (action.kind != "power" or _is_attack(action.ref)
            or T.row_damage(world, actor, action.ref) > 0)


def hides_from_nobody(world: Any, actor: int, action: Action) -> bool:
    """Is this hiding from nobody but the fallen? They aren't looking. #2394."""
    return action.kind == "hide" and set(action.targets).isdisjoint(foes(world, actor))


#: What is aimed at one creature and isn't a power.
AIMED = {"charge", "grab", "bull_rush", "coup_de_grace"}


def at_the_unfound(world: Any, actor: int, action: Action) -> set[int]:
    """The hidden enemies this aims at in melee or at range. Camille, 2026-12-29, on
    looking first: *"1 is good"*. Close and area attacks stay open. #2645.

    A blind creature isn't held back: it is no better off for looking.
    """
    if action.kind not in AIMED:
        p = get(action.ref) if action.kind == "power" and action.ref else None
        if p is None or not p.reach.kind.startswith(("melee", "ranged")):
            return set()
    return {t for t in action.targets if actor in hidden_from(world, t)
            and not revealed(world, t)} & set(enemies(world, actor))


def _the_standing(world: Any, actor: int, options: list[Any]) -> list[Any]:
    """Several enemies to pick one of, without the fallen while another stands. #2256.

    For a row that aims each swing by itself. `foes` may be older than its last swing,
    so who is down is asked afresh. Anything else to pick from comes back as it is.
    """
    who = [o for o in options if isinstance(o, int)]
    if not who or not set(who) <= set(enemies(world, actor)):
        return options
    up = [e for e in who if not _is_down(world, e) or _undying(world, e)]
    return up or options


def _picked(world: Any, actor: int, options: list[Any], what: Any) -> Any:
    """The creature it does most good to pick, for `Cast.whom`. #2340.

    `max` keeps the first of two as good, and a decline goes last.
    """
    def missing(eid: int) -> int:
        health = world.get(eid, Health)
        return health.max_hp - health.hp if health is not None else 0

    def worth(eid: int) -> Any:
        if what.to == "harm":
            return T.risked(world, eid, what.hp or 1)
        if what.to == "swing":
            return max((T.risked(world, eid, T.takes_off(world, what.by, ref, eid))
                        for ref in what.ways.get(eid, ())), default=0.0)
        if what.to == "aid":
            return T.output(world, eid)
        if what.to == "guard":
            return T.risked(world, eid, 1)
        if what.to == "heal":
            return (_is_down(world, eid), missing(eid))
        return max((T.takes_off(world, actor, ref, eid)
                    for ref in T.swings(world, actor)), default=0.0)

    who = [o for o in options if isinstance(o, int)]
    if what.to in ("aid", "guard"):
        who = [e for e in who if not _is_down(world, e)] or who
    elif what.to != "heal":
        # "One creature" may be a friend, and is not while a foe will do.
        who = [e for e in who if e in enemies(world, actor)] or who
    elif len(who) < len(options) and not any(map(missing, who)):
        return options[-1]
    return max(who, key=worth) if who else options[0]


def aimed_at_the_best(policy: Any, world: Any, encounter: Any, actor: int,
                      action: Action) -> Action:
    """The same attack on "up to N" creatures, aimed at those it is worth most on.

    The menu offers such a row once, with whoever comes first in the list. #2226. Each
    is weighed alone, and the fallen are left out (#2205).
    """
    if action.kind != "power" or not action.targets:
        return action
    p = get(action.ref)
    if p is None or p.target.everyone or max(p.target.count, len(action.targets)) < 2 or not (
            _is_attack(action.ref) or T.row_damage(world, actor, action.ref) > 0):
        return action
    up = foes(world, actor)
    pool = [e for e in candidates(world, actor, p, action.origin, action.branch,
                                  action.augment) if e in up]
    n = len(action.targets)
    if not pool or (len(pool) <= n and set(pool) == set(action.targets)):
        return action
    if len(pool) > n:
        worth = {e: policy.score(world, encounter, actor, replace(action, targets=(e,)))
                 for e in pool}
        pool.sort(key=lambda e: -worth[e])
    got = pick_targets(world, pool, replace(p.target, count=max(n, p.target.count)))[:n]
    return replace(action, targets=tuple(got))


def wasted_on_a_gate(world: Any, actor: int, action: Action) -> bool:
    """An attack on nothing but a gate or a wall that is not worth making. #2221.

    That is any attack on one that stands on the actor's own side, and a daily attack on
    any: a gate gives way to at-will blows as well, and the daily is gone until tomorrow.
    And any attack on one that it is no slower to walk round. #2349.
    """
    if action.kind not in ("power", "charge") or not action.targets:
        return False
    if all(world.get(t, Trap) is not None for t in action.targets):
        # Hitting one that will do our side no harm. #2076.
        return not any(trap_threat(world, actor, t) for t in action.targets)
    if any(world.get(t, Barrier) is None for t in action.targets):
        return False
    if action.kind == "power" and not (
            _is_attack(action.ref) or T.row_damage(world, actor, action.ref) > 0):
        return False
    if set(enemies(world, actor)).isdisjoint(action.targets):
        return True
    p = get(action.ref) if action.ref else None
    if p is not None and p.usage is Usage.DAILY:
        return True
    return all(quicker_round(world, actor, t, action.ref) for t in action.targets)


def quicker_round(world: Any, actor: int, gate: int, ref: str = "") -> bool:
    """Would walking round take no longer than breaking the gate down? #2349."""
    foes = [f for f in enemies(world, actor)
            if world.get(f, Barrier) is None and world.get(f, Position) is not None]
    more = saved_by(world, actor, gate, foes)
    if more is None:
        return False
    blow = (T.row_damage(world, actor, ref) if ref else 0) or 1
    return more <= speed(world, actor) * max(1.0, world.need(gate, Health).hp / blow)


def inert(world: Any, actor: int, ref: str) -> bool:
    """Would this row accomplish nothing whatever?

    No attack line, no damage against the baseline, and no effect laid. **All three**,
    because any one alone is an ordinary row: a zone deals no damage as it goes down,
    a buff declares no attack, a mark lays an effect and does neither.

    `threat.row_damage` and `threat.row_effects` already answer two of the three off a
    scratch-board run, so this costs a cache lookup after the first ask.

    **What it is for.** `is_power` is a flat +6.0 and nothing asked whether the row
    could do anything, so the scorer spent **231 of 1,127 party decisions at level 10
    on rows that provably accomplish nothing** -- 20% of its turns -- while the
    monsters did it zero times, holding three or four attack rows each against a
    character's dozens of utilities. #264.
    """
    store = T.memo(world, INERT)
    key = (actor, ref)
    got = store.get(key)
    if got is None:
        p = get(ref) if ref else None
        # **Order is cost, and `_can_aim` goes last.** `row_damage` and
        # `row_effects` are memoised scratch-board runs; `_can_aim` ends in
        # `dsl.candidates`, which walks geometry. Short-circuit means it is
        # only asked of a row that has an attack line and no damage.
        if (p is None
                or T.row_damage(world, actor, ref) > 0
                or (p.attack is not None and _can_aim(world, actor, p))):
            got = False
        else:
            got = not T.row_effects(world, actor, ref)
        store[key] = got
    return got


def _can_aim(world: Any, actor: int, p: Any) -> bool:
    """Can this row's attack actually be pointed at somebody from here?

    **An `Attack` header used to exempt a row from `inert` outright**, and
    that is the fault #314 lists fourth: *"a declared-attack row with an
    empty target list collects full credit"*. `is_power` is `+6.0`, so a row
    that can reach nobody scored as a live attack -- and the exemption also
    hid it from `scripts/scorecard.py`'s `inert_chosen` counter, which is
    `inert` itself (`inert = D.inert`), so the count could never show it.

    So the header now only exempts the row when the attack has somewhere to
    go. Everything else is unchanged: a row that reaches nobody falls
    through to the damage and effect tests exactly as a non-attack row does,
    so a buff or a zone is judged on what it lays, not on this.

    **`side == "self"` is always aimable and must not be asked of
    `candidates`**, which returns `[]` for a self-target of count 0 -- so
    reading its emptiness as "cannot aim" would call every self-targeted
    attack inert. That is the trap in this change and the reason this is a
    named function rather than one `and` clause.
    """
    from combat_engine.engine.dsl import candidates

    aim = p.target_of(0)
    if getattr(aim, "side", "") == "self":
        return True
    return bool(candidates(world, actor, p))


#: More than `inert_wastes_action` takes away, and far less than a blow.
ANY_STANCE = 0.75
#: Hit points a blow must gain before a boost is used up on it.
WORTH_A_BOOST = 0.5


def is_stance(world: Any, actor: int, ref: str) -> bool:
    """Does this row's card call it a stance?"""
    p = get(ref) if ref else None
    return p is not None and Keyword.STANCE in keywords_of(world, actor, p)


def stance_value(world: Any, actor: int, ref: str) -> float:
    """Hit points of blows gained by taking this stance, over the rounds left.

    Against the one it would end, so two alike are worth nothing to swap. An
    at-will one with little or no gain to measure is worth `ANY_STANCE` to
    somebody in none: better than wasting the action and than nothing else. A
    limited one is not, or it would be spent for standing there. #1923.
    """
    if not is_stance(world, actor, ref) or running(world, actor, ref):
        return 0.0
    now = world.effects.stance_of(actor)
    gain = T.stance_gain(world, actor, ref) - (
        T.stance_gain(world, actor, now.by or now.label) if now is not None else 0.0)
    worth = gain * T.rounds_left(world, actor)
    p = get(ref)
    if now is None and p is not None and p.usage is Usage.AT_WILL:
        return max(ANY_STANCE, worth)
    return worth


def passes(world: Any, actor: int, target: int, dc: int, purpose: str) -> float:
    """The chance that a Heal check on `target` comes off. A check has no automatic miss."""
    from combat_engine.engine.skills import modifier

    need = dc - modifier(world, actor, "heal", target=target, purpose=purpose)
    return min(1.0, max(0.0, (21 - need) / 20))


def steadied(world: Any, actor: int, action: Action) -> float:
    """What a Heal check that ends a friend's death saves is worth. #2439."""
    if action.kind != "stabilise":
        return 0.0
    return sum(T.near_death(world, t) * T.a_death(world, t)
               * passes(world, actor, t, STABILISE_DC, "") for t in action.targets)


def helps(world: Any, encounter: Encounter, actor: int) -> list[tuple[int, int, bool, float]]:
    """What it could do this turn for each friend who is down, from close enough: whom, from
    how many squares, whether it costs the main action, and the hit points it is worth. #2627.

    A Heal check from beside them, or a power that heals. A walk is weighed by it. So it is
    by a fallen foe to burn before it gets up. #2690.
    """
    from combat_engine.engine.components import Build, Undying
    from combat_engine.engine.dsl import usable

    known, mine = world.get(actor, Powers), world.get(actor, Side)
    if known is None or mine is None:
        return []
    out: list[tuple[int, int, bool, float]] = []
    down = [e for e, side in world.each(Side) if side.team is mine.team and e != actor
            and _is_down(world, e) and alive(world, e) and world.get(e, Position) is not None]
    bodies = [e for e, mark in world.each(Undying)
              if mark.burnable is not None and mark.burnable() and e in foes(world, actor)
              ] if world.get(actor, Build) is not None else []
    if not down and not bodies:
        return out
    # What it has left to spend, and who lies where: a heal changes both.
    store, key = T.memo(world, BEST), (
        _round(world), actor, "helps", str(world.get(actor, Budget)),
        tuple((e, world.need(e, Health).hp, is_(world, e, Condition.STABLE)) for e in down),
        tuple(bodies))
    if key in store:
        return store[key]
    ways: list[tuple[int, Action]] = []
    for ref in known.known:
        p = get(ref)
        if (p is None or p.attack is not None or p.triggers or p.reach is None
                or p.target.side not in ("ally", "team", "any")
                or p.action not in (ActionType.STANDARD, ActionType.MINOR)
                or p.reach.kind not in ("melee", "ranged", "close_burst")
                or not heals(ref) or not known.available(ref)
                or not encounter.can_spend(actor, p.action) or not usable(world, actor, p)[0]):
            continue
        ways.append((max(1, T.how_far(world, actor, p)),
                     Action(kind="power", ref=ref, cost=p.action)))
    for who in down:
        health, theirs, can = world.need(who, Health), world.get(who, Powers), list(ways)
        if encounter.can_spend(actor, ActionType.STANDARD):
            if (world.get(who, Build) is not None and health.surges > 0 and theirs is not None
                    and theirs.times("second-wind") == 0):
                can.append((1, Action(kind="use_second_wind", cost=ActionType.STANDARD)))
            if is_(world, who, Condition.DYING) and not is_(world, who, Condition.STABLE):
                can.append((1, Action(kind="stabilise", cost=ActionType.STANDARD)))
        for far, way in can:
            f = doctrine_features(world, encounter, actor, replace(way, targets=(who,)))
            worth = f.get("healing_given", 0.0) + f.get("hp_swing", 0.0)
            if worth > 0:
                out.append((who, far, way.cost is ActionType.STANDARD, worth))
    if encounter.can_spend(actor, ActionType.STANDARD):
        out += [(body, 1, True, worth) for body in bodies
                if (worth := T.output(world, body)) > 0]
    store[key] = out
    return out


def helped_from(world: Any, encounter: Encounter, actor: int, sq: Any,
                blow: float = 0.0, main: bool = True) -> float:
    """What a turn is worth from `sq`: the blow or a friend helped instead of it, and another
    friend helped with the small action. One friend is raised once. #2627.

    `main` False: the main action is gone."""
    pos, near = world.get(actor, Position), []
    for who, far, costs, worth in helps(world, encounter, actor):
        body = squares(world, who)
        if (world.grid.apart(standing_at(pos, sq), body) <= far
                and any(world.grid.line_of_effect(sq, at) for at in body)):
            near.append((who, costs, worth))
    small = [(who, worth) for who, costs, worth in near if not costs]
    best = blow + max((worth for _, worth in small), default=0.0)
    for who, costs, worth in near if main else ():
        if costs:
            best = max(best, worth + max((w for t, w in small if t != who), default=0.0))
    return best


def freed(world: Any, actor: int, action: Action) -> float:
    """What the saving throws this power hands out are worth. #2561. And the one that
    first aid gives, by the chance that the check comes off. #1065."""
    if action.kind == "grant_save":
        return sum(T.a_save(world, t) * passes(world, actor, t, FIRST_AID_SAVE_DC, "saving throw")
                   for t in action.targets)
    given = T.hands_a_save(action.ref) if action.ref and action.kind == "power" else None
    if given is None:
        return 0.0
    side = world.need(actor, Side).team
    ours = [t for t in ((actor,) if given[0] == "me" else action.targets or creatures(world))
            if (s := world.get(t, Side)) is not None and s.team is side]
    worth = [T.save_worth(world, action.ref, t) for t in ours]
    # Where it picks one itself, the menu names nobody.
    return sum(worth) if action.targets or given[0] == "me" else max(worth, default=0.0)


def guards(world: Any, actor: int, action: Action) -> bool:
    """Is this a power on the user alone that may guard it, and isn't in place yet? #2560."""
    p = get(action.ref) if action.ref else None
    return (p is not None and action.kind == "power" and p.attack is None
            and p.body is not None and not p.triggers and p.target.side == "self"
            and not is_stance(world, actor, action.ref)
            and not running(world, actor, action.ref))


def used_up(world: Any, actor: int, ref: str) -> bool:
    """Is this a thing it carries that is gone once used, and not one it wears?"""
    from combat_engine.engine.dsl import _consumables_held

    return _consumables_held(world, actor, ref) > 0


def lifted_blows(world: Any, actor: int, action: Action) -> float:
    """What a power with no attack adds to its friends' own blows, in what those take from
    the enemy. #2278.

    A friend counts who stands where the power reaches, and only against somebody it can
    get at this round.
    """
    from combat_engine.engine.dsl import area_of

    if action.kind != "power" or not action.ref or not T.may_lift(action.ref) or running(
            world, actor, action.ref):
        return 0.0
    ours, filled = {a for a in allies(world, actor)
                    if a != actor and alive(world, a) and not _is_down(world, a)}, None
    named, row = [t for t in action.targets if t in ours], get(action.ref)
    if named:
        ours = set(named)
    elif (filled := T.inside(world, actor, action.ref, action.branch)) is not None:
        ours = {a for a in ours if stands_in(world, actor, action, filled, a)}
    else:
        area = area_of(world, actor, row, action.origin, action.branch, action.augment)
        ours = {a for a in ours if not area.isdisjoint(squares(world, a))}
    got = 0.0
    for mate in sorted(ours):
        better, harder, rounds = T.lifted(
            world, actor, action.ref, mate, bool(named), action.branch)
        if not named and filled is not None:
            rounds = min(rounds, filled.rounds)     # Its area may be gone sooner. #2629.
        ref = T._plain_blow(world, mate) if better > 0 or harder > 0 else ""
        if not ref:
            continue
        blow, best = get(ref), 0.0
        far = T.how_far(world, mate, blow) + speed(world, mate)
        for foe in foes(world, mate):
            if distance_between(world, mate, foe) > max(1, far):
                continue
            lands = T.chance(world, mate, foe, blow)
            lands = 1.0 if lands is None else min(0.95, lands + better / 20)
            more = (T.expected_vs(world, mate, ref, foe, attack=round(better))
                    - T.expected_vs(world, mate, ref, foe) + lands * harder)
            best = max(best, min(T.output(world, foe), T.risked(world, foe, more)))
        got += best * min(rounds, T.rounds_left(world, mate))
    return got


def stands_in(world: Any, actor: int, action: Action, filled: T.Inside, who: int) -> bool:
    """Would `who` be inside the area this power makes? #2629."""
    from combat_engine.engine.dsl import area_of

    if filled.around is not None:
        return world.grid.apart(squares(world, actor), squares(world, who)) <= filled.around
    area = area_of(world, actor, get(action.ref), action.origin, action.branch, action.augment)
    return not area.isdisjoint(squares(world, who))


def guarded_inside(world: Any, actor: int, action: Action) -> float:
    """What a power does for friends inside its area by what it keeps off them, and by what
    it does to enemies inside. #2629.

    A friend is counted for as long as the area lasts. An enemy for one round, as it can
    walk out.
    """
    if action.kind != "power" or not action.ref or running(world, actor, action.ref):
        return 0.0
    filled = T.inside(world, actor, action.ref, action.branch)
    if filled is None:
        return 0.0
    got = 0.0
    if filled.up or filled.off:
        for mate in allies(world, actor):
            # `guard` has seen to the user, if the power is aimed at it.
            if (_is_down(world, mate) or not alive(world, mate)
                    or (mate == actor and guards(world, actor, action))
                    or not stands_in(world, actor, action, filled, mate)):
                continue
            got += T.risked(world, mate, T.less_taken(world, mate, filled.up, filled.off)
                            * min(filled.rounds, T.rounds_left(world, mate)))
    for foe in foes(world, actor) if filled.foes else ():
        if stands_in(world, actor, action, filled, foe):
            got += (T.potential(world, foe) * T.denial(world, foe, filled.foes)
                    + T.enabled(world, foe, filled.foes))
    return got


def bled(world: Any, actor: int, action: Action) -> float:
    """What a thing that hurts its user each turn costs over the rounds left, in the user's
    own output: to use it, or to leave it in where `action` would take it out. #2749."""
    p = get(action.ref) if action.ref else None
    if (p is None or p.attack is not None or p.triggers or p.target.side != "self"
            or action.kind not in ("power", "drop")
            or running(world, actor, action.ref) != (action.kind == "drop")):
        return 0.0
    lost = T.bleeds(world, actor, action.ref)
    return T.risked(world, actor, lost * T.rounds_left(world, actor)) if lost else 0.0


def later_blows(world: Any, actor: int, action: Action) -> float:
    """Hit points that a power on its user alone adds to the blows still to come. #1102.

    An oil, a blessing on a weapon: nothing to see when it is used, and the AI had no price
    for one. Counted for the rounds left, or once if the next hit uses it up.
    """
    p = get(action.ref) if action.ref else None
    if (p is None or action.kind != "power" or p.attack is not None or p.body is None
            or p.triggers or tuple(action.targets) not in ((), (actor,))
            or is_stance(world, actor, action.ref) or is_shape(world, actor, action.ref)
            or running(world, actor, action.ref)
            or (used_up(world, actor, action.ref) and not spending.may(world, actor))):
        return 0.0
    gain, stays = T.lifts(world, actor, action.ref)
    if gain < WORTH_A_BOOST:
        return 0.0
    # Paid for with this turn's blow, it has one round less to pay it back.
    rounds = T.rounds_left(world, actor) - (action.cost is ActionType.STANDARD)
    return gain * (rounds if stays else min(1.0, rounds))


def is_shape(world: Any, actor: int, ref: str) -> bool:
    """Does this row only change the user's own shape, as often as it likes? #2293."""
    p = get(ref) if ref else None
    return (p is not None and p.usage is Usage.AT_WILL and p.attack is None
            and p.reach is not None and p.reach.kind == "personal"
            and Keyword.POLYMORPH in keywords_of(world, actor, p)
            and not is_stance(world, actor, ref))


def shape_gain(world: Any, actor: int, ref: str, blow: Action | None = None) -> float:
    """Hit points the best blow of this turn gains by changing shape first. #2293.

    The shape does nothing by itself: its worth is in the rows it opens, less those it
    shuts. Nothing without an attack left to make. A blow counts from where the
    creature stands, and one on a single enemy from as far as it can still walk.

    `blow` is the one it would strike as it is. Dailies are left out on both sides: one
    that is being saved is no reason to stay, or to change.
    """
    from combat_engine.engine.components import Powers
    from combat_engine.engine.grid import distance

    known, budget = world.get(actor, Powers), world.get(actor, Budget)
    here = _square(world, actor)
    if known is None or budget is None or here is None or budget.standard < 1:
        return 0.0
    # The change is paid with the minor, or else with the move.
    walk = speed(world, actor) if budget.move + min(0, budget.minor - 1) > 0 else 0
    off = min((distance(here, sq) + extra(world, actor, here, f)
               for f in foes(world, actor) if (sq := _square_of(world, f)) is not None),
              default=None)
    if off is None:
        return 0.0
    after = T.open_after(world, actor, ref)
    now = then = 0.0
    for r in T.swings(world, actor):
        p = get(r)
        if (p is None or p.reach is None or p.usage is Usage.DAILY
                or not known.available(r)):
            continue
        shut = T.shut_out(world, actor, r)
        if shut and r not in after:
            continue
        caught = _in_area(world, actor, here, r) or int(
            p.reach.kind != "personal" and off <= walk + max(1, T.how_far(world, actor, p)))
        worth = T.row_damage(world, actor, r) * caught if caught else 0.0
        if not shut:
            now = max(now, worth)
        if r in after:
            then = max(then, worth)
    if blow is not None:
        now = max(now, T.row_damage(world, actor, blow.ref) * len(blow.targets))
    return then - now


def _laid_by(label: str, ref: str) -> bool:
    """`a1 attack+2` is `a1`'s, and `a10 reach+2` is not. #2038."""
    return label.startswith(ref) and not label[len(ref):len(ref) + 1].isalnum()


def running(world: Any, actor: int, ref: str) -> bool:
    """Is what this row lays already in place on this creature?

    **Three places to look, and the effect label alone is not enough.** A fighter's
    aura row labels its effect with the feature's own printed words rather than
    its ref (`p12660`), so there is nothing with
    the ref in it -- and puts the ref on the *zone* instead, via
    `c.aura(1, label=c.ref)`. Checking labels alone therefore missed it entirely, and
    the row was re-cast twice a turn for seven consecutive rounds while its wizard
    died four squares away.

    So: an effect whose label carries the ref, a **zone of that name this creature
    owns**, or a stance of that name. `swaps_stance` in `policy.features` catches only
    rows tagged with `Keyword.STANCE`, and this row's keywords are empty while its
    body calls `c.stance`, so that guard could not see it either.
    """
    if any(_laid_by(eff.label, ref) for eff in world.effects.of(actor)):
        return True
    for _, zone in world.zones.all():
        if zone.owner == actor and zone.label == ref:
            return True
    stance = world.effects.stance_of(actor)
    return stance is not None and _laid_by(stance.label, ref)


def _square_of(world: Any, eid: int) -> Any:
    pos = world.get(eid, Position)
    return pos.square if pos is not None else None


#: What a creature swings when handed an opportunity attack, when it has no
#: `Powers.basic` of its own to name.
#:
#: **Read off the creature, not hard-coded.** `Powers.basic` says it plainly -- "a
#: monster points at one of its own abilities; everyone else uses the engine's melee
#: basic" -- and this asked for the literal `"mba"` from everybody. A monster has no
#: row by that id, so `row_damage` returned 0 and **every provocation against a
#: monster was priced at nothing**: two enemies standing over the wizard came to
#: -0.25 where the flat penalty alone is -9.


def provoked(world: Any, actor: int, action: Action, leap: int = 0) -> list[int]:
    """Everybody who gets an opening from this move, by `movement.step`'s own test.

    Nobody, for a shift or a teleport. It priced those as a walk, so stepping back with
    care cost as much as turning one's back. #2390.
    """
    if action.kind in NO_OPENING:
        return []
    from combat_engine.engine.movement import provoked_along, threats_to
    from combat_engine.engine.query import can_answer

    store = T.memo(world, OPENERS)
    key = (_round(world), actor)
    threats = store.get(key)
    if threats is None:
        threats = store[key] = threats_to(world, actor)
    # Who has an opportunity action left is asked once for a whole menu.
    now = (len(world.bus.log), world.turn)
    asked, able = store.get(("able", actor), (None, threats))
    if asked != now:
        able = {foe: where for foe, where in threats.items() if can_answer(world, foe)}
        store["able", actor] = now, able
    path = action.path or ([action.dest] if action.dest is not None else [])
    return provoked_along(world, actor, path, able, _GOES.get(action.kind, action.kind),
                          able=True, leap=leap)


#: What `movement.step` calls each way of going, where the menu has another word.
_GOES = {"move": "walk", "jump": "walk", "crawl": "walk", "move_in_zone": "walk"}


def provokers(world: Any, actor: int, action: Action, leap: int = 0) -> list[int]:
    """Which enemies would get a free swing if `actor` made this move.

    The creatures and not a yes or no, because the *cost* of provoking is what each of them
    would do with the swing and they do not all hit equally hard.

    A foe is there once however many of its squares the route leaves, because it has
    one opportunity action a turn. #330, #2390.
    """
    who = foes(world, actor)
    return [foe for foe in provoked(world, actor, action, leap) if foe in who]


def stops(world: Any, actor: int, action: Action, giving: list[int]) -> list[tuple[float, Any]]:
    """Where a hit would end this move, each with its chance, in the order it meets them.
    `giving`: who gets an opening from it. #2636."""
    holding = [foe for foe in giving if T.stops_walkers(world, foe)]
    pos = world.get(actor, Position)
    if not holding or pos is None:
        return []
    from combat_engine.engine.movement import threats_to

    threats, out, at = threats_to(world, actor), [], pos.square
    for sq in action.path or [action.dest]:
        here, there = standing_at(pos, at), standing_at(pos, sq)
        for foe in [f for f in holding if (here - there) & threats.get(f, frozenset())]:
            holding.remove(foe)
            out.append((T.chance(world, foe, actor, get(_basic_of(world, foe)),
                                 how="opportunity") or 0.0, at))
        at = sq
    return out


def gets_by(world: Any, actor: int, action: Action) -> float:
    """The chance that nobody ends this move on the way. #2636."""
    if not any(T.stops_walkers(world, foe) for foe in foes(world, actor)):
        return 1.0
    return math.prod(1 - p for p, _ in stops(
        world, actor, action, provokers(world, actor, action)))


def pins(world: Any, actor: int, sq: Any) -> float:
    """What the foes beside `sq` lose, in hit points a round, if whoever stands there can end
    their walk past it. #2636.

    A foe that would rather hit somebody else has to get by first. It loses the difference
    between that and hitting this one, by the chance that it is stopped. One that shoots, or
    has its best prey beside it already, loses nothing. Nor does a mindless one: it goes for
    whoever is nearest, and that is this one.
    """
    if not T.stops_walkers(world, actor):
        return 0.0
    from combat_engine.engine.movement import _threat

    pos, basic, total = world.need(actor, Position), get(_basic_of(world, actor)), 0.0
    me, still = standing_at(pos, sq), T.Pinned(cannot_move=True)
    for foe in foes(world, actor):
        if (mindless(world, foe) or _is_down(world, foe) or world.grid.apart(
                me, squares(world, foe)) > _threat(world, actor, foe)):
            continue
        stays = max([T.per_round(world, foe, still)] + [
            T.expected_vs(world, foe, ref, actor) for ref in T.swings(world, foe)
            if world.need(foe, Powers).available(ref)])
        lands = T.chance(world, actor, foe, basic, how="opportunity") or 0.0
        total += lands * max(0.0, T.potential(world, foe) - stays)
    return total


def _basic_of(world: Any, eid: int) -> str:
    """Which row this creature swings on an opportunity attack."""
    from combat_engine.engine.components import Powers

    known = world.get(eid, Powers)
    return (known.basic if known is not None and known.basic else "mba")


def watchers(world: Any, actor: int) -> list[int]:
    """Enemies whose reach already covers `actor`, so each gets a free swing.

    The *other* way a creature concedes an opportunity attack, and the commoner one:
    not by walking out of a reach but by firing a ranged or area power while someone
    is standing over it. `provokers` answers the movement case; this answers this
    one, and they are different creatures.

    **Found by reading a transcript.** A wizard fired a ranged row with three melee
    enemies on it, took six opportunity attacks and about 27 damage in one turn, and
    the scorer had charged it a flat -9 -- the same as it would have charged for one
    enemy, because `threat_conceded` was wired into the movement branch alone.
    """
    from . import _reach_of

    here = _square_of(world, actor)
    if here is None:
        return []
    out = []
    for foe in foes(world, actor):
        there = _square_of(world, foe)
        if (there is not None and world.grid.apart({here}, {there}) <= _reach_of(world, foe)
                and can_answer(world, foe)):
            out.append(foe)
    return out


#: How many fights a day is. Camille's figure, and `policy/CLAUDE.md` states it:
#: "What a fight costs is surges, dailies and action points, and **a day is four
#: fights**." #305 measures against the same number -- a 4-fight day needs 18 dailies
#: and the party has 12.
DAY = 4

#: When the enemy side still has this much capability left relative to ours, a limited
#: row costs nothing: the fight needs it now. At 1.0 the line is "they can still
#: out-fight us", which is Camille's wording on #305 -- "only use limited resources
#: when threat is above some threshold".
THRESHOLD = 1.0

#: How hard the reservation may bite, as a multiple of the row's own worth.
#:
#: **Needed because the day factor alone cannot reach the decision.** `day` is at most
#: `(4-1)/4 = 0.75`, so without this the cost could never exceed three quarters of what
#: the row is worth -- and a daily only loses to an at-will when the charge exceeds
#: roughly `daily_worth - atwill_worth`, which on a level-10 board is about 27 of 40.
#: Measured at `RESERVE = 1.0`: the easy-fight charge came out at 16.4 against a 40-point
#: daily, the daily still netted 23.6 against an at-will's 13, and dailies in an L-3
#: fight went *up* rather than down.
#:
#: This is the one hand-set number in the family and it is declared rather than hidden:
#: a daily's true cost is what it would have been worth in a later fight, which no board
#: state contains. Everything else here is read off the board.
RESERVE = 2.0

#: How badly hurt an ally has to be before a limited row becomes free regardless of how
#: the fight is going. **Bloodied, and a quarter was measured and rejected.**
#:
#: It is a generous release -- it fires on about 92% of the dailies actually chosen,
#: because in any real fight somebody is usually under half. Tightening it to a quarter
#: ("about to drop") did reduce easy-fight spending, and cost more than it saved:
#:
#:      release at        <= 1/2    <= 1/4
#:      L-3 dailies          6.8      6.2
#:      L+0 drops            3.0      5.6     <- and wins 7/8 -> 6/8
#:      L+3 rounds          10.5     12.1     drops 12.2 -> 13.8
#:
#: Removing it altogether is worse again: drops went 40 -> 74 and one fight ran to 31
#: rounds. So the party genuinely needs these rows, which is Camille's point on #305 --
#: a daily that stops incoming damage saves surges, and surges are what a day is made
#: of. The remaining easy-fight spend is a **budget** problem, not a pricing one.
EMERGENCY = 0.5


def reserved(world: Any, actor: int, worth: float) -> float:
    """What spending a daily costs, in hit points, beyond what the row itself does.

    **The one quantity here that is not read off the board**, and it says so. A daily's
    true cost is what it would have been worth in a later fight, which no board state
    contains. Camille's call is to approximate it with two factors:

    * **how much of the day is left.** A daily spent in the first of four fights has
      three fights to regret it in; one spent in the last has none. `world.fights_left`
      carries this and defaults to `DAY`, because a standalone fight is still a fight in
      a day -- defaulting to 1 would make the cost zero everywhere except in the one
      instrument that plays days, which is how a term comes to decide nothing.
    * **whether this fight needs it.** While the enemy side can still out-fight ours the
      cost is nothing: that is what a daily is *for*. Once the fight is in hand it costs
      full price, which is the "spent it on a nearly-dead enemy" case.

    Returned as a positive cost; `DOCTRINE` carries the sign.

    **Encounter rows are deliberately not reserved at all.** They come back on a short
    rest, so there is no day to hoard them across and the honest cost is zero -- which
    is why `usage_encounter` is deleted rather than converted. `usage_daily` -3.0 and the
    untabled `+6.0`-while-desperate bonus in `weigh` are both replaced by this.

    What this does **not** do is answer #305 on its own terms. That issue is about a
    whole day's budget and this is still a per-decision price; the day factor only bites
    when something sets `fights_left`, which today is `fight.py --fights` alone.
    """
    if worth <= 0:
        return 0.0
    left = max(1, int(getattr(world, "fights_left", DAY) or DAY))
    day = (left - 1) / left
    if day <= 0:
        return 0.0
    mine = world.get(actor, Side)
    if mine is None:
        return 0.0
    # **Somebody on our side is about to drop, so hold nothing back.** The side-capacity
    # ratio below cannot say this, and that is measured rather than argued: with the
    # ratio alone, dailies fell 187 -> 171 at level 10 and party drops went 40 -> 74 with
    # one fight running to 31 rounds. Capacity is a whole-side figure and what kills a
    # character is local -- the party reads as ahead while one of it is two hits from the
    # floor. The `+6.0`-while-desperate bonus this replaced was covering exactly that
    # case, gated on the *acting* creature's hit points; this asks about the whole side,
    # because a controller holding a daily while the fighter dies is the same failure.
    for ally in creatures(world):
        if not alive(world, ally):
            continue
        side = world.get(ally, Side)
        if side is None or side.team is not mine.team:
            continue
        health = world.get(ally, Health)
        if health is not None and health.max_hp and \
                T.effective_hp(world, ally) <= health.max_hp * EMERGENCY:
            return 0.0
    other = Team.ENEMY if mine.team is Team.PC else Team.PC
    need = min(1.0, losing(world, mine.team, other) / THRESHOLD) if THRESHOLD else 1.0
    return worth * day * (1.0 - need) * RESERVE


def losing(world: Any, ours: Any, theirs: Any) -> float:
    """Who wins the race: rounds to kill us, over rounds to kill them.

    Above 1.0 they drop us first and a limited row is what it is for; below 1.0 we are
    ahead and spending one is waste. Both halves are hit points over hit points a round,
    so the units cancel and the figure means the same thing at every level.

    **This replaced a ratio of two `T.capacity` figures, which was not a difficulty
    measure at all.** `capacity` is `sum(threat * effHP)` and `threat` is itself divided
    by the *other* side's hit-point pool, so the ratio of two capacities multiplies both
    pools back in and reads as neither side's danger. Measured at round one against a
    level-10 party, with the paradigm held fixed per seed:

        opposition built at   L-3    L+0    L+3
        old capacity ratio   1.74   1.25   9.45     <- not even ordered
        THRESHOLD was 1.0, so `need` saturated at 1.0 in all three arms and the
        reservation charged **nothing** at round one, at any difficulty. Raising
        THRESHOLD to 1.5 changed the level-5 arm not at all, which is what sent me
        looking at the measure instead of the constant.
    """
    def output(team: Any) -> float:
        # **`potential`, not `per_round`.** `per_round` is reach-limited -- it asks what
        # a creature can do from where it stands *now* -- and at the top of a fight
        # everybody is spread out, so every melee creature reads 0 and the fight looks
        # safe. Measured: a level-10 elite pair read 10.1 output between them at setup
        # because one of the two could not reach anybody yet. `potential` drops the
        # reach test and asks what a round looks like once the creature is standing
        # where it wants to be, which is the right question for "who wins the race".
        return sum(T.potential(world, e) for e in creatures(world)
                   if alive(world, e)
                   and (s := world.get(e, Side)) is not None and s.team is team)

    def hp(team: Any) -> float:
        return sum(float(T.effective_hp(world, e)) for e in creatures(world)
                   if alive(world, e)
                   and (s := world.get(e, Side)) is not None and s.team is team)

    mine_out, their_out = output(ours), output(theirs)
    if mine_out <= 0:
        return 1.0 if their_out > 0 else 0.0
    if their_out <= 0:
        return 0.0
    # Rounds each side needs. The ratio is "their clock over ours", so bigger is worse.
    kill_them = hp(theirs) / mine_out
    kill_us = hp(ours) / their_out
    return kill_them / kill_us if kill_us else 1.0


def conceded(world: Any, actor: int, foes: list[int]) -> float:
    """What conceding these swings costs, in hit points of my own output.

    **Camille's correction, and the reason this is not a flat number.** A
    provocation is priced at what it actually hands over, and a -5.0 that does not
    move with the hitter cannot say that: a brute's free swing and a minion's are
    the same -5.0 to `LinearPolicy` and are not remotely the same event.

    **Against my own hit points, not my side's pool.** Camille's second refinement,
    and it is the one that matters: 15 damage is an inconvenience to an 85-hit-point
    fighter and most of a wizard. Measured against the pool, the wizard's danger
    disappeared into the party's total, and all three reviewers of a level-10 sweep
    independently found the same death -- a wizard taking the same opportunity
    attack four rounds running, losing 55 of 61 hit points, never stepping away.
    Divided by its own health, that fourth provocation prices at nearly everything
    it has.

    Clamped at 1, because a creature can only be killed once, so the figure reads
    directly as "this fraction of the way to dropping me".

    **Scaling it by the creature's own `threat` was tried and is wrong.** It keeps
    the shared currency -- losing me costs the enemy my whole three rounds -- but it
    inverts the thing this is for: the fighter's output is worth more than the
    wizard's, so the product made a swing at the 85-hit-point fighter *dearer* than
    the same swing at the 63-hit-point wizard. Fragility is the signal wanted here
    and hit points are what carry it.

    **It overstates non-lethal damage and that is a deliberate simplification.**
    Losing a quarter of your hit points does not cut your output by a quarter -- in
    these rules you fight at full strength until you drop. Read it as risk rather
    than as loss: a quarter of the way to contributing nothing.
    """
    if not foes:
        return 0.0
    health = world.get(actor, Health)
    if health is None or health.hp <= 0:
        return 0.0
    # **Hit points, and `expected_vs` rather than `row_damage`.** #314. This used to
    # return `incoming / my_hp` clamped at 1 -- a fraction, which could only be
    # compared with other fractions, and which priced a swing that would kill me the
    # same as one that would take me to 1. `T.risked` keeps the fragility reading
    # Camille built this for (divide by my own health, not my side's pool) and adds
    # what the fraction could not say: *what is at risk*, which is my own output.
    #
    # `expected_vs` scales by the real chance of the swing landing against my real
    # defences; `row_damage` is the baseline figure and charged a soldier and a
    # wizard the same for standing next to the same brute.
    incoming = sum(T.expected_vs(world, f, _basic_of(world, f), actor, how="opportunity")
                   for f in foes)
    return T.risked(world, actor, incoming)


def still_up(world: Any, actor: int, foes: list[int]) -> float:
    """The chance that none of these swings drops `actor`, each hit an average one."""
    left, stands = T.effective_hp(world, actor), 1.0
    for foe in foes:
        if world.get(foe, Stats) is None:
            continue    # A conjured thing gets an opening and has nothing to swing. #2502.
        ref = _basic_of(world, foe)
        lands = T.chance(world, foe, actor, get(ref)) or 0.0
        if lands and T.expected_vs(world, foe, ref, actor) / lands >= left:
            stands *= 1.0 - lands
    return stands


def _in_area(world: Any, actor: int, origin: Any, ref: str) -> int:
    """How many living enemies a row fired from `origin` would catch.

    Deliberately geometric and cheap -- distance against the row's own size --
    rather than the exact targeting `dsl` would do. This is asked for every
    candidate square of every move, which is thousands of times a turn, and the
    question it answers is "would stepping here bring more of them under the
    blast" where a square or two of error does not change the answer.
    """
    p = get(ref)
    if p is None or p.attack is None or p.reach is None:
        return 0
    kind, size = p.reach.kind, max(1, T.how_far(world, actor, p))
    if kind == "personal":
        return 0
    caught = 0
    for foe in foes(world, actor):
        there = _square_of(world, foe)
        if there is None or _lies_there(world, foe, ref):
            continue
        if world.grid.apart({origin}, {there}) <= size and not walled_off(
                world, actor, origin, foe):
            caught += 1
    # A melee or ranged row hits one creature however many are in range; an area
    # one hits everything it covers, and that is the whole difference here.
    return caught if kind in ("close_burst", "close_blast", "area_burst", "wall") \
        else min(1, caught)


def charge_reach(world: Any, eid: int) -> int:
    """How far away a creature can be and still be charged by this one.

    A charge moves up to speed and must end adjacent, so a target at distance `d`
    is chargeable when `d - 1 <= speed`: **speed + 1**. Zero for a creature with no
    melee attack to charge with, since a charge ends in a melee basic.

    The closing-path requirement `actions._charges` enforces is not re-checked here
    -- that needs a path per candidate square, and this is asked of every square of
    every move. So this is an upper bound: it can say "chargeable" where a wall
    makes it false, and never the reverse.
    """
    from combat_engine.engine.components import Movement, Powers

    known = world.get(eid, Powers)
    if known is None or not known.basic:
        return 0
    if not fights_in_melee(world, eid):
        return 0
    move = world.get(eid, Movement)
    return (move.speed if move is not None else 6) + 1


def threatens_from(world: Any, actor: int) -> int:
    """How far the enemy that reaches furthest could reach `actor`.

    Their melee reach **and their charge**, which is Camille's point: standing seven
    squares from something with speed six is standing inside its reach, and a scorer
    that only counted adjacency could not see that. This is the band a creature that
    does not want to be in melee should stay outside of.
    """
    from . import _reach_of

    worst = 0
    for foe in foes(world, actor):
        worst = max(worst, _reach_of(world, foe), charge_reach(world, foe))
    return worst


def best_from(world: Any, actor: int, origin: Any, charge: bool = True) -> float:
    """The best expected damage this creature could do from `origin`.

    A share of the enemy side's health, so it is the same currency as
    `threat_removed` and `conceded`. Used as a *difference* between two squares --
    Camille's rule: "compare expected consequences from the move vs the
    differential between the best attack after moving, and the best action without
    taking the OA". A close blast that would catch the whole enemy party is worth
    a free swing against you, and nothing in a flat provocation penalty can say so.

    **A square you could charge from counts as a square you could attack from.**
    Camille's rule, and it is what lets this term reward an approach that does not
    arrive. Without it, `best_from` paid only for squares with a target already in
    reach, so a creature ten squares out gained nothing by closing to seven and
    simply stopped -- measured, `idle_melee` went from 10 to 42 when
    `closes_distance` was removed and this was all that was left.

    It makes the figure a **step** rather than a gradient: non-zero inside charge
    range, zero outside it, flat within. That is the distinction worth having and it
    cannot saturate the way squares-travelled did, because there is only one step.

    It only counts squares, so it is a hope for the next turn. `charge=False` leaves it out,
    and `best_now` asks for one that can really be made.
    """
    from combat_engine.engine.components import Powers

    store = T.memo(world, BEST)
    key = (_round(world), actor, origin, charge)
    hit = store.get(key)
    if hit is not None:
        return hit
    known = world.get(actor, Powers)
    theirs = world.get(actor, Side)
    if known is None or theirs is None:
        return 0.0
    best = 0.0
    for ref in T.swings(world, actor):
        # **Only what it could actually use.** Counting a spent daily inflated
        # every destination equally by the best thing the creature owns, which is
        # both wrong and invisible -- the move looks worth an opportunity attack
        # on the strength of a card that is face down.
        if not known.available(ref) or T.shut_out(world, actor, ref):
            continue
        caught = _in_area(world, actor, origin, ref)
        if not caught:
            continue
        hit = T.row_damage(world, actor, ref)
        if get(ref).reach.kind == "melee" and T.minds_the_edge(world, actor, ref) \
                and any(_flanked_from(world, actor, origin, foe)
                        for foe in foes(world, actor)):
            # A rogue deals about twice as much from a flank. #2502.
            hit = max(hit, T.row_damage(world, actor, ref, sort=frozenset({T.OPEN})))
        best = max(best, hit * caught)
    # The charge, if this square is one it could charge from. Its damage is the
    # basic attack's, since that is what a charge swings.
    span = charge_reach(world, actor) if charge else 0
    if span:
        from combat_engine.engine.grid import distance

        basic = known.basic
        for foe in foes(world, actor) if not T.shut_out(world, actor, basic) else ():
            there = _square_of(world, foe)
            if there is None or _lies_there(world, foe, basic):
                continue
            if (2 <= distance(origin, there) + extra(world, actor, origin, foe) <= span
                    and not walled_off(world, actor, origin, foe)):
                best = max(best, T.row_damage(world, actor, basic))
                break
    # **Hit points, not a share of the enemy pool.** #314. Dividing by the pool made
    # `reach_gained` a difference of two fractions that needed `SHARE` to mean
    # anything beside a hit-point figure, and the pool shrinks as the fight goes on,
    # so the same reposition was worth more in round six than in round one for no
    # tactical reason whatever.
    store[key] = best
    return best


def best_now(world: Any, actor: int) -> float:
    """The best expected damage it could do this turn without walking first: a blow from
    where it stands, or a charge if there is one to make. #2626.

    `best_from` says yes to a charge with somebody in the way, or from two squares off.
    """
    from combat_engine.engine.charge import runs

    here, budget = _square_of(world, actor), world.get(actor, Budget)
    struck, hoped = best_from(world, actor, here, charge=False), best_from(world, actor, here)
    if hoped <= struck or budget is None or budget.standard <= 0 or budget.move <= 0:
        return struck
    store, key = T.memo(world, BEST), (_round(world), actor, "a charge")
    if key not in store:
        store[key] = bool(runs(world, actor))
    return hoped if store[key] else struck


def fights_in_melee(world: Any, actor: int) -> bool:
    """Has this creature any melee attack at all?

    **The gate on `takes_flank`, and it was missing.** A flank is +2 to hit *for
    a melee attack*, so it is worth nothing to a creature that never makes one --
    and rewarding it regardless sent the wizard walking into contact to stand in
    a flanking square it could not use. Measured: with the flank bonus ungated,
    the party provoked 92 opportunity attacks over 20 fights at level 5 against
    `LinearPolicy`'s 53, and the excess was "moved away", not ranged attacks.

    Read off what the creature knows rather than off its role, because a role is
    a label and this is a question about the rows in hand.

    **`close_burst` and `close_blast` are not melee and counting them here was a
    bug of mine.** A close burst 3 is centred on the caster and reaches three
    squares, so it wants space, not adjacency. Including them made the wizard --
    whose only attacks are bursts, blasts and ranged rows -- report `True`, which
    sent it to the *melee* tier of `worth_standing` looking for a square next to
    something, and handed it `takes_flank` for a +2 it can never spend. The
    kiting rule Camille asked for could not apply to the one character that most
    needed it.
    """
    from combat_engine.engine.components import Powers

    known = world.get(actor, Powers)
    if known is None:
        return False
    for ref in known.known:
        p = get(ref)
        if p is None or p.attack is None or p.reach is None:
            continue
        if p.reach.kind == "melee":
            return True
    # A hero who knows no melee power may still live by the sword in hand. Asked
    # of the damage and not of the rows, because a wizard's basic attack is a
    # melee one too and a row that rolls nothing can still look like an attack.
    hit = T.row_damage(world, actor, known.basic) if known.basic else 0.0
    return hit > 0 and all(
        hit >= T.row_damage(world, actor, r) for r in T.swings(world, actor))


def edge_in_melee(world: Any, actor: int) -> bool:
    """Has it a melee blow that does more to somebody it flanks than land more often?"""
    return any(get(ref).reach.kind == "melee" and T.minds_the_edge(world, actor, ref)
               for ref in T.swings(world, actor)
               if get(ref) is not None and get(ref).reach is not None)


def _flanked_from(world: Any, actor: int, origin: Any, target: int) -> bool:
    """`_would_flank`, asked once a round for each square."""
    store = T.memo(world, BEST)
    key = (_round(world), actor, origin, target, "flank")
    if key not in store:
        store[key] = _would_flank(world, actor, origin, target)
    return store[key]


def _would_flank(world: Any, actor: int, dest: Any, target: int) -> bool:
    """Would standing at `dest` flank `target`, given where the allies are?

    `Grid.flanks` takes two squares and the target's space and checks adjacency
    itself, so this asks about a square the creature is not standing in -- which
    is the whole point, and why nothing has to be moved to find out.
    """
    from combat_engine.engine.query import _flanks_anyhow, can_act

    space = squares(world, target)
    if not space:
        return False
    near = world.grid.around(space, 1)
    beside, own = dest in near, _flanks_anyhow(world, actor) > 0
    for mate in flankers(world, actor):
        # One who can't act is no partner in it.
        if mate in (target, actor) or not alive(world, mate) or not can_act(world, mate):
            continue
        at = squares(world, mate)
        # For some, beside the same enemy is enough, from any side. #2744.
        if beside and at & near and (own or _flanks_anyhow(world, mate) > 1):
            return True
        if any(world.grid.flanks(dest, b, space) for b in at):
            return True
    return False


@cache
def _trades_places(ref: str) -> bool:
    """Does this power only swap its user with the one it names? Read off its code."""
    from types import CodeType

    p = get(ref) if ref else None
    if p is None or p.body is None or p.attack is not None or p.on is not None:
        return False
    todo: list[Any] = [c for c in [getattr(p.body, "__code__", None)] if c]
    while todo:
        code = todo.pop()
        if "swap" in code.co_names:
            return True
        todo += [c for c in code.co_consts if isinstance(c, CodeType)]
    return False


def _swaps_to(world: Any, actor: int, action: Action) -> Any:
    """The square a swap would put the actor in, or None if this is no swap. #2061."""
    if len(action.targets) != 1 or action.targets[0] == actor or not _trades_places(action.ref):
        return None
    return _square_of(world, action.targets[0])


def _lets_it_act(world: Any, encounter: Encounter, actor: int, action: Action) -> bool:
    """Does ending this hold give back an attack this turn?

    True only when the hold bars everything but itself and a few named things, and
    a standard action is left once the ending is paid for. With none left the
    creature keeps the shelter until its next turn. #2291.
    """
    from combat_engine.engine.components import Powers

    known = world.get(actor, Powers)
    budget = world.get(actor, Budget)
    if (action.kind != "drop" or known is None or budget is None
            or action.ref not in known.only_actions or encounter.one_action(actor)):
        return False
    # A minor or a move pays for the ending. With neither, a standard has to.
    if budget.minor + budget.move > 0:
        return budget.standard >= 1
    return budget.standard >= 2


def _uses_the_attack(world: Any, encounter: Encounter, actor: int, action: Action) -> bool:
    """Is the standard action gone once this is done? A move costs it too, when the
    move action is already spent, and so does anything for who has one action. #2432."""
    if encounter.one_action(actor):
        return action.cost is not ActionType.FREE
    if action.cost is not ActionType.MOVE:
        return action.cost is ActionType.STANDARD
    budget = world.get(actor, Budget)
    return budget is not None and budget.move <= 0


def _is_attack(ref: str) -> bool:
    """Does this row roll an attack a flank could help?

    `Power.attack` being None does not settle it -- `Attack`'s own docstring
    sanctions declaring the attack in the body, and all 118 of one class's ranged
    rows do -- so `provokes` is read as the second signal, being derived from the
    range line rather than from the header's attack block.
    """
    p = get(ref) if ref else None
    return p is not None and (p.attack is not None or p.provokes)


def sets_up_flank(world: Any, actor: int, dest: Any) -> bool:
    """Would standing at `dest` leave an ally a flank it could take next turn?

    `docs/AI_DOCTRINE.md`: "Setting up a flank (moving to a square where an ally can
    shift or move into flanking) is nearly as good as flanking." Nothing scored it,
    so a creature would only ever take a flank that was *already* available --
    measured, 94 of 439 chosen movement actions ended in a flank and none of them
    was chosen for what it offered anybody else.

    The square that flanks with `dest` across a Medium enemy is the one diametrically
    opposite, `2 * foe - dest`, which is what makes this cheap enough to ask of every
    candidate square. `Grid.flanks` then confirms it, so a Large creature -- where
    the reflection is not exact -- is answered correctly rather than approximately.

    An ally counts if it could *reach* that square: within its speed, which is the
    "move into flanking" half of the sentence, and adjacency covers the shift half
    as a special case of it.
    """
    from combat_engine.engine.components import Movement
    from combat_engine.engine.grid import distance

    mates = [m for m in flankers(world, actor) if m != actor and alive(world, m)]
    if not mates:
        return False
    for foe in foes(world, actor):
        space = squares(world, foe)
        if not space or min(distance(dest, s) for s in space) > 1:
            continue        # not adjacent from `dest`, so no flank to offer
        for s in space:
            opposite = (2 * s[0] - dest[0], 2 * s[1] - dest[1])
            if not world.grid.passable(opposite):
                continue
            # Free, or already held by the ally that would use it -- a mate
            # standing there is a flank taken, not one set up, and `takes_flank`
            # has already scored that case.
            held = world.grid.occupant(opposite)
            if held is not None and held not in mates:
                continue
            if not world.grid.flanks(dest, opposite, space):
                continue
            for mate in mates:
                here = _square_of(world, mate)
                move = world.get(mate, Movement)
                if here is None or move is None:
                    continue
                if distance(here, opposite) <= move.speed:
                    return True
    return False


def _would_be_flanked(world: Any, actor: int, dest: Any) -> bool:
    """Would two enemies flank `actor` at `dest`?"""
    space = frozenset({dest})
    near = foes(world, actor)
    for i, one in enumerate(near):
        for other in near[i + 1:]:
            for a in squares(world, one):
                for b in squares(world, other):
                    if world.grid.flanks(a, b, space):
                        return True
    return False


#: How long a trap's hold lasts, by the word its card is kept in.
_TRAP_LASTS = {"save": When.SAVE_ENDS, "turn": When.EOTNT, "start": When.SOTNT,
               "trap": When.EONT, "next": When.SONT, "fight": When.ENCOUNTER}


def _trap_does(steps: Any) -> tuple[float, list[T.Laid], bool]:
    """What a trap's hit does beside its damage: more damage, what it holds with and for
    how long, and whether it takes everything. Shoves and an ended walk aren't here. #2574.

    Nor being hurt more by one kind of damage. A turn that ends is counted as one lost.
    """
    from combat_engine.engine.components import Mod
    from combat_engine.engine.conditions import RULES
    from combat_engine.engine.rng import average, dice_or_flat
    from combat_engine.engine.traps import _LESS
    from combat_engine.engine.types import DEFENCES

    more: float = 0.0
    holds: list[T.Laid] = []
    dies = False
    for what, *how in steps:
        if what in ("both", "crit"):
            # On a critical the first, and otherwise the second if it has one.
            hurts, held, kills = _trap_does(how if what == "both" else how[1:])
            more, holds, dies = more + hurts, holds + held, dies or kills
        elif what in ("dies", "drops"):
            dies = True
        elif what == "heal":
            more -= how[0]
        elif what == "over":
            holds.append(T.Laid(when=When.EONT, conditions=(Condition.STUNNED,)))
        elif what == "damage":
            more += average(dice_or_flat(how[0]))
        elif what == "ongoing":
            more += how[0] / T.SAVE_CHANCE
        elif what == "fall":
            more += average(f"{max(1, how[0] // 2)}d10")
        elif what == "grab":
            holds.append(T.Laid(when=When.SAVE_ENDS, conditions=(Condition.IMMOBILIZED,)))
            more += how[1] / T.SAVE_CHANCE if how[1:] else 0
        elif what not in ("push", "pull", "slide", "back", "stop", "surge"):
            words, lasts, extra = (
                (how[0], how[1], how[2] if how[2:] else {}) if what == "hold"
                else (what, how[0] if how else "start", {}))
            if burn := extra.get("burn"):
                more += burn[0] / T.SAVE_CHANCE
            if fails := extra.get("fails"):
                # Once for each failed save before the one that ends it.
                hurts, held, kills = _trap_does((fails,))
                more += hurts * (1 - T.SAVE_CHANCE) / T.SAVE_CHANCE
                holds, dies = holds + held, dies or kills
            known = tuple(Condition(w) for w in words.split() if w in _WORDS)
            by, on = extra.get("less") or (0, "")
            worse = [key for word in on.split() for key in _LESS[word]]
            shown = tuple((d, -by) for d in DEFENCES if d.value in worse)
            bare = extra.get("open_", False) or any(
                RULES[c].grants_ca for c in known if c in RULES)
            if known or worse or bare:
                holds.append(T.Laid(
                    when=_TRAP_LASTS.get(lasts, When.EONT), conditions=known, grants_ca=bare,
                    mods=tuple(Mod(what=key, value=-by) for key in worse), defences=shown))
    return more, holds, dies


def _worse(steps: Any) -> list[Any]:
    """What the holds among these steps turn into on a failed save. #2600."""
    out = []
    for what, *how in steps:
        if what in ("both", "crit"):
            out += _worse(how if what == "both" else how[1:])
            continue
        extra = how[-1] if how and isinstance(how[-1], dict) else {}
        if then := extra.get("worse"):
            out.append(then)
    return out


_WORDS = frozenset(c.value for c in Condition)


def _trap_deals(world: Any, victim: int, eid: int) -> tuple[float, float]:
    """What being hit by this trap takes from `victim`: its hit points, and what the hold
    it leaves costs in hit points of its own output. #981, #2574."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.rng import average, dice_or_flat
    from combat_engine.engine.traps import _already

    trap, all_of_it = world.need(eid, Trap), float(T.effective_hp(world, victim))
    # Some do something else to one who is on the floor already, or slowed. #2575.
    steps, hurt = _already(world, eid, victim, trap.on_a_hit)

    def does(steps: Any) -> tuple[float, float]:
        more, holds, dies = _trap_does(steps)
        held = (T.potential(world, victim) * T.denial(world, victim, holds)
                + T.enabled(world, victim, holds)) if holds else 0.0
        if dies:
            more = max(more, all_of_it)
        # What it turns into on a failed save, for the chance that the save fails. #2600.
        for then in _worse(steps):
            hurts, holds_ = does((then,))
            more += (1 - T.SAVE_CHANCE) * hurts
            held += (1 - T.SAVE_CHANCE) * holds_
        return more, held

    more, held = does(steps)
    try:
        dmg = average(dice_or_flat(trap.damage)) if trap.damage and hurt else 0.0
    except ValueError:
        dmg = 0.0
    return max(0.0, dmg + more), held


def _trap_costs(world: Any, actor: int, eid: int) -> float:
    """What being hit by this trap costs, in hit points of its own output."""
    hurt, held = _trap_deals(world, actor, eid)
    return (T.risked(world, actor, hurt) if hurt else 0.0) + held


def _trap_reaches(world: Any, eid: int) -> list[tuple[int, Team]]:
    """Whom this trap could hit from where it is, and whose side each is on."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.traps import covers

    trap = world.need(eid, Trap)
    reach, near = covers(world, eid), []
    for who in creatures(world):
        side = world.get(who, Side)
        if side is None or not alive(world, who) or squares(world, who).isdisjoint(reach):
            continue
        if trap.spares and kinds_of(world, who) & set(trap.spares):
            continue
        if (trap.spares_foes or trap.aims == "enemies") and side.team is not Team.PC:
            continue
        if trap.aims == "bloodied" and not bloodied(world, who):
            continue
        near.append((who, side.team))
    return near


def _trap_odds(world: Any, who: int, eid: int) -> float:
    """This trap's chance to hit `who`."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.query import defence
    from combat_engine.engine.traps import _DEFENCES
    from combat_engine.engine.types import Defense

    trap = world.need(eid, Trap)
    if not trap.attack:
        return 1.0
    need = defence(world, who, _DEFENCES.get(trap.defence, Defense.REF)) - trap.attack
    return min(0.95, max(0.05, (21 - need) / 20))


def _trap_fires(world: Any, actor: int, eid: int, by: int | None = None) -> float:
    """What this trap going off once more takes from `actor`'s side, less what it takes
    from the other. `by` is who sets it off, if anybody: what it does then has no chance
    in it. Without them it picks one by chance, and each is counted for a share. #2579."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.traps import prey

    trap, team = world.need(eid, Trap), world.need(actor, Side).team
    one = trap.shape in ("melee", "ranged") or trap.aims == "trigger"
    near = _trap_reaches(world, eid)
    if by is not None and (trap.shape in ("", "melee") or trap.aims == "trigger"
                           or by in {who for who, _ in near}):
        near, one = [(who, world.need(who, Side).team) for who in prey(world, eid, by)], False
    lost = sum((1 if side is team else -1) * _trap_odds(world, who, eid)
               * _trap_costs(world, who, eid)
               for who, side in near if not _is_down(world, who))
    return lost / max(1, len(near)) if one else lost


def trap_answers(world: Any, actor: int, eid: int, lands: float, breaks: float) -> float:
    """What hitting this trap brings on `actor`'s side, with that chance to land and that
    share of what it has left taken off. #2579."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.traps import _as, suppressed

    trap, lost = world.get(eid, Trap), 0.0
    if trap is None or suppressed(world, eid):      # Other scenery can be hit as well.
        return 0.0
    for what, *how in trap.when_struck:
        if what == "attack":
            with _as(trap, how[0] if how else {}):
                lost += _trap_fires(world, actor, eid, actor)
        elif what == "hurts":
            points, _kind, far = how
            near, team = spread(frozenset(squares(world, eid)), far), world.need(actor, Side).team
            lost += lands * sum(
                (1 if side.team is team else -1) * T.risked(world, who, float(points))
                for who in creatures(world) if (side := world.get(who, Side)) is not None
                and alive(world, who) and not _is_down(world, who)
                and not near.isdisjoint(squares(world, who)))
    for what, *how in trap.when_broken:
        if what == "attack":
            with _as(trap, how[0]):
                lost += breaks * _trap_fires(world, actor, eid)
    return lost


def _by_a_door(world: Any, actor: int, eid: int, spared: Any, action: Action) -> float:
    """The chance that this opens a door the trap minds, in a way it doesn't spare. #2416."""
    from combat_engine.engine.actions import BREAK_PURPOSE, _forcing, door_odds
    from combat_engine.engine.traps import _doors

    door = world.grid.door_at(action.dest, action.side) if action.dest is not None else None
    if door is None or not door.shut or door not in _doors(world, eid):
        return 0.0
    broken = action.kind == "force_door" and _forcing(world, door)[1] == BREAK_PURPOSE
    if ("broken" if broken else "picked" if door.picked else "") in spared:
        return 0.0
    return door_odds(world, actor, action)


@contextmanager
def _as_if_open(world: Any, action: Action) -> Iterator[None]:
    """With the door this opens standing open. Shut, it shields whoever opens it from the
    trap behind, and that shield is gone by the time it goes off. The board is lent copies:
    to swing the door itself and back would lose its bar and its lock. #2416."""
    door = None
    if action.kind in ("door", "force_door") and action.dest is not None:
        door = world.grid.door_at(action.dest, action.side)
    if door is None or not door.shut:
        yield
        return
    grid = world.grid
    kept = {name: getattr(grid, name)
            for name in ("blocking", "porous", "edges", "opaque", "aims")}
    fills = frozenset() if door.sides else door.squares
    grid.blocking = grid.blocking - fills
    grid.porous = {sq: what for sq, what in grid.porous.items() if sq not in fills}
    grid.edges = {pair: what for pair, what in grid.edges.items() if pair not in door.sides}
    grid.opaque, grid.aims = grid.opaque - door.sides, {}
    try:
        yield
    finally:
        for name, was in kept.items():
            setattr(grid, name, was)


def sets_a_trap_off(world: Any, actor: int, action: Action) -> float:
    """What the traps this sets off take from `actor`'s side, less what they take from the
    other: a fire power where one hears it, a blow over one that blows up, a door. #2252.

    Only those that are found. A step onto one is `_hazard_at`'s.
    """
    from combat_engine.engine.components import Initiative, Trap
    from combat_engine.engine.dsl import area_of
    from combat_engine.engine.traps import covers, sets_off, suppressed

    waiting = [(eid, trap) for eid, trap in world.each(Trap)
               if trap.woken_on and trap.found and not trap.sprung
               and world.get(eid, Initiative) is None and not suppressed(world, eid)]
    if not waiting:
        return 0.0
    row = get(action.ref) if action.ref else None
    kinds = {str(k.value) for k in keywords_of(world, actor, row)} if row is not None else set()
    if row is not None and row.cls == "item":
        kinds.add("item")
    blow, team = row is not None and row.attack is not None, world.need(actor, Side).team
    lost = 0.0
    for eid, trap in waiting:
        words = {what: how for what, *how in trap.woken_on}
        own = frozenset(squares(world, eid))

        def near(who: int, far: int | None, own: frozenset = own) -> bool:
            return far is None or not (spread(own, far) if far else own).isdisjoint(
                squares(world, who))

        mine, chance, by = sets_off(world, eid, actor), 0.0, actor
        if (mine and "uses" in words and kinds & set(words["uses"][0])
                and near(actor, words["uses"][1])) or (
                mine and blow and "attacks" in words and near(actor, words["attacks"][0])) or (
                blow and "caught" in words
                and (not words["caught"][0] or kinds & set(words["caught"][0]))
                and not own.isdisjoint(area_of(
                    world, actor, row, action.origin, action.branch, action.augment))) or (
                mine and "leaves" in words and action.kind in ("move", "run", "charge")
                and action.dest is not None and near(actor, 0)):
            chance = 1.0
        elif blow and "struck" in words and (
                not words["struck"][0] or kinds & set(words["struck"][0])):
            missed = 1.0
            for t in action.targets:
                if near(t, words["struck"][1]) and sets_off(world, eid, t):
                    lands, by = T.chance(world, actor, t, row), t
                    missed *= 1.0 - (1.0 if lands is None else lands)
            chance = 1.0 - missed
        elif mine and "opens" in words and action.kind in ("door", "force_door"):
            chance = _by_a_door(world, actor, eid, words["opens"][0], action)
        if not chance:
            continue
        with _as_if_open(world, action):
            if trap.initiative is not None:
                # It wakes, and from then on it has a turn.
                for side in {s for _, s in _trap_reaches(world, eid)}:
                    got = _trap_rounds(world, eid, side)
                    lost += chance * (got if side is team else -got)
                if "at once" not in words:
                    continue
            lost += chance * _trap_fires(world, actor, eid, by)
            for side in {s for _, s in _trap_reaches(world, eid)}:
                got = _keeps_on(world, eid, side)
                lost += chance * (got if side is team else -got)
        # A patch that blows up sets off the others of its kind that it reaches.
        gone, left = {eid}, [eid] if "caught" in words and "again" not in words else []
        while left:
            reached = covers(world, left.pop())
            for other, its in waiting:
                if other not in gone and its.ref == trap.ref and not reached.isdisjoint(
                        squares(world, other)):
                    gone.add(other)
                    left.append(other)
                    lost += chance * _trap_fires(world, actor, other)
    return lost


def _trap_rounds(world: Any, eid: int, team: Team) -> float:
    """What this trap takes from `team` with a turn of its own for as long as a fight is
    looked ahead."""
    from combat_engine.engine.components import Trap

    trap, near, total = world.need(eid, Trap), _trap_reaches(world, eid), 0.0
    for who, side in near:
        if side is not team or _is_down(world, who):
            continue
        hurt, held = _trap_deals(world, who, eid)
        odds = _trap_odds(world, who, eid)
        # Held again while held is no worse: nobody loses more than all it would do.
        total += (T.ROUNDS * odds * min(hurt, float(T.effective_hp(world, who)))
                  + min(T.ROUNDS * odds * held, T.ROUNDS * T.potential(world, who)))
    if trap.shape in ("melee", "ranged") or trap.aims == "trigger":
        total /= max(1, len(near))
    return total


def _keeps_on(world: Any, eid: int, team: Team) -> float:
    """What a trap that goes on attacking once it is set off takes from `team` after its
    first attack. #2599."""
    from combat_engine.engine.components import Trap

    turns = world.need(eid, Trap).goes_on
    if turns is None:
        return 0.0
    share = min(1.0, turns[1] / T.ROUNDS) if turns[1] else 1.0
    return share * _trap_rounds(world, eid, team)


def trap_threat(world: Any, actor: int, eid: int) -> float:
    """What this trap would still do to `actor`'s side, as `threat.output` is for a foe.

    Only one with a turn of its own, by whom it reaches now and its chance to hit them.
    One that waits to be stepped on is walked round, and breaking it gains nothing, but
    for a friend it has hold of. #2076, #2579.
    """
    from combat_engine.engine.components import Initiative, Trap
    from combat_engine.engine.traps import _holds

    trap, mine = world.get(eid, Trap), world.get(actor, Side)
    if trap is None or mine is None or trap.disabled:
        return 0.0
    store, key = T.memo(world, TRAPS), (_round(world), eid, "threat", mine.team)
    if key in store:
        return store[key]
    total = _trap_rounds(world, eid, mine.team) if world.get(
        eid, Initiative) is not None else 0.0
    for who, eff in _holds(world, eid):
        if (side := world.get(who, Side)) is not None and side.team is mine.team:
            laid = T.Laid(when=eff.when, conditions=eff.conditions)
            total += T.potential(world, who) * T.denial(world, who, [laid])
    store[key] = total
    return store[key]


def landings(world: Any, actor: int, action: Action) -> list[tuple[float, Action, list[int]]]:
    """Where this jump may come down, each with its chance, as a walk that ends there, and
    who gets an opening from it: the squares in the air count for that. #2555.

    Nothing in those squares is set off, so they aren't on the walk's way.
    """
    from combat_engine.engine.movement import leaps
    from combat_engine.engine.skills import modifier

    store = T.memo(world, LEAPS)
    key = (len(world.bus.log), world.turn, actor)
    ways, more = store.get(key) or (None, 0)
    if ways is None:
        store.clear()
        ways, more = store[key] = (
            leaps(world, actor), modifier(world, actor, "athletics", purpose="jump"))
    leap = ways.get(action.dest)
    if leap is None:
        return [(1.0, replace(action, kind="move"), provokers(world, actor, action))]
    run = leap.path[:len(leap.path) - leap.length]
    odds: dict[int, float] = {}
    for die in range(1, 21):
        far = min(leap.length, max(0, die + more) // leap.per + 1)
        odds[far] = odds.get(far, 0.0) + 1 / 20
    out = []
    for far, chance in sorted(odds.items()):
        at = leap.path[len(run) + far - 1]
        flown = replace(action, dest=at, path=leap.path[:len(run) + far])
        out.append((chance, replace(action, kind="move", dest=at, path=(*run, at)),
                    provokers(world, actor, flown, far)))
    return out


def climbings(world: Any, actor: int, action: Action) -> list[tuple[float, Action]]:
    """Where this climb leaves it, each with its chance, as a walk that ends there: at the
    top, or still at the foot. A climb of several turns counts for the part done. #2200."""
    from combat_engine.engine.movement import climb_offers

    store = T.memo(world, CLIMBS)
    key = (len(world.bus.log), world.turn, actor)
    ways = store.get(key)
    if ways is None:
        store.clear()
        ways = store[key] = climb_offers(world, actor)
    offer, pos = ways.get(action.dest), world.get(actor, Position)
    if offer is None or pos is None:
        return [(1.0, replace(action, kind="move"))]
    foot = offer.path[-1] if offer.path else pos.square
    side = range(pos.size.squares)

    def body(sq: Any) -> list[Any]:
        return [(sq[0] + i, sq[1] + j) for i in side for j in side]

    up = climbs_in(world, actor, body(foot), body(offer.to)) * min(
        1.0, offer.far / max(1, offer.left))
    return [(up, replace(action, kind="move")),
            (1.0 - up, replace(action, kind="move", dest=foot, path=offer.path))]


def _falls(world: Any, actor: int, dest: Any, path: Any = ()) -> float:
    """What the falls on this way put at risk: 1d10 for every two squares down. #2555."""
    from combat_engine.engine.falling import SQUARES_PER_DIE, airborne

    pos = world.get(actor, Position)
    if pos is None or not world.grid.elevation or airborne(world, actor):
        return 0.0
    # On its own feet it falls nowhere: it climbs down, or flies over. #2360.
    if (mv := world.get(actor, Movement)) and (mv.modes.get("climb") or mv.modes.get("fly")):
        return 0.0
    # Whoever starts on a ledge has no height of its own yet. #2360.
    at, dice = max(pos.height, world.grid.stand(pos.squares)), 0
    for sq in (*path, *(() if dest is None else (dest,))):
        low = world.grid.floor(sq)
        dice += max(0, at - low) // SQUARES_PER_DIE
        at = low
    return T.risked(world, actor, 5.5 * dice) if dice else 0.0


def lets_go(world: Any, actor: int, action: Action, dest: Any) -> float:
    """What the holds are worth that this move would end, in hit points. #2592.

    A hold ends when its holder walks out of reach, unless it takes the captive along. What
    is lost is the attack that needs somebody held, over the best other one, for as long as
    the fight is looked ahead; and that the held one can go where it likes again.
    """
    from combat_engine.engine.movement import _threat
    from combat_engine.engine.resolve import _mods

    kinds = {"move": "walk", "run": "run", "charge": "charge", "shift": "shift"}
    if action.kind not in kinds:
        return 0.0
    lost, here = 0.0, _square_of(world, actor)
    for victim in world.relations.targets(Relation.GRABBED_BY, actor):
        body = squares(world, victim)
        me = {(x - here[0] + dest[0], y - here[1] + dest[1]) for x, y in squares(world, actor)}
        if min(distance(a, b) for a in me for b in body) <= max(1, _threat(world, actor)):
            continue
        if _mods(world, actor, "hauls", {"target": victim, "kind": kinds[action.kind]}) > 0:
            continue
        lost += T.hold_worth(world, actor, victim)
    return lost


def _went_already(world: Any, eid: int, word: str, often: str) -> bool:
    """Has this other attack of the trap had its go, in this fight or in this turn? #2110."""
    from combat_engine.engine.events import TrapSprung, TurnStart

    for past in reversed(world.bus.log):
        if isinstance(past, TrapSprung) and past.trap == eid and past.why == word:
            return True
        if often == "turn" and isinstance(past, TurnStart):
            return False
    return False


def _more_of_it(world: Any, actor: int, eid: int, here: set[Any], there: set[Any],
                trod: set[Any], left: set[Any]) -> tuple[float, float, float]:
    """What this trap's other attacks cost: on the way, where this creature would then
    stand, and where it stands now. #2110."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.events import Moved
    from combat_engine.engine.query import since_turn_began
    from combat_engine.engine.traps import _as, sets_off

    trap, way, after, now = world.need(eid, Trap), 0.0, 0.0, 0.0
    if not sets_off(world, eid, actor):
        return way, after, now
    own = frozenset(squares(world, eid))

    def costs(over: dict[str, Any]) -> float:
        with _as(trap, over):
            return _trap_costs(world, actor, eid)

    for what, *how in trap.woken_on:
        # A turn ended beside it brings the first attack.
        if what == "ends":
            near, cost = spread(own, how[0]) if how[0] else own, costs({})
            after += cost * (not near.isdisjoint(there))
            now += cost * (not near.isdisjoint(here))
    for what, *how in trap.also:
        if what not in ("enters", "leaves", "starts", "stays"):
            continue
        far, often, over = how
        if _went_already(world, eid, what, often) and (often == "once" or what in (
                "enters", "leaves")):
            continue
        near = spread(own, far) if far else own
        if what in ("enters", "leaves"):
            if not near.isdisjoint(trod if what == "enters" else left):
                way += costs(over)
        elif what == "starts":
            cost = costs(over)
            after += cost * (not near.isdisjoint(there))
            now += cost * (not near.isdisjoint(here))
        elif not near.isdisjoint(here) and not any(
                isinstance(e, Moved) and e.actor == actor
                for e in since_turn_began(world, actor)):
            cost = costs(over)          # only for one that stays where its turn began
            after += cost * (there == here)
            now += cost
    return way, after, now


def _on_its_turn(world: Any, actor: int, eid: int, here: Any, dest: Any) -> tuple[float, float]:
    """What a trap with a turn of its own costs this creature at `dest`, and at `here`: its
    first attack or the one for whoever is close, and then any other. #2110."""
    from combat_engine.engine.components import Trap
    from combat_engine.engine.traps import _as, covers

    trap, store = world.need(eid, Trap), T.memo(world, TRAPS)

    def blow(n: int, over: dict[str, Any]) -> tuple[frozenset[Any], float]:
        with _as(trap, over):
            if (reach := store.get((_round(world), eid, n))) is None:
                reach = store[(_round(world), eid, n)] = covers(world, eid)
            if trap.aims == "nobody" or (dest not in reach and here not in reach):
                return reach, 0.0
            cost = _trap_costs(world, actor, eid)
            if trap.shape in ("melee", "ranged") or trap.aims == "trigger":
                cost /= 1 + sum(not squares(world, e).isdisjoint(reach)
                                for e in creatures(world) if e != actor and alive(world, e))
            return reach, cost

    reach, cost = blow(-1, {})
    after, now = cost * (dest in reach), cost * (here in reach)
    for n, (what, *how) in enumerate(trap.also):
        if what not in ("near", "then"):
            continue
        reach, cost = blow(n, how[0])
        after = cost if what == "near" and dest in reach else after + (
            cost if what == "then" and dest in reach else 0.0)
        now = cost if what == "near" and here in reach else now + (
            cost if what == "then" and here in reach else 0.0)
    return after, now


def _hazard_at(world: Any, actor: int, dest: Any, path: Any = (), walks: bool = False) -> float:
    """What found, armed traps in `dest` or on the way there would cost it. `#981`.

    **Hit points of its own output put at risk**, through `threat.risked`,
    which is the currency `conceded` and `threat_conceded` already work in.
    So the number is *derived from the printed damage* and the weight beside
    it only carries the sign -- which is what `#314` requires of a new term
    and what `into_enemy_zone` and `into_difficult` are not.

    Four gates, and each one is a reading rather than a convenience:

    * **`found`** -- DMG2's *"terrain they know about"*, twice. Without it
      every creature dodges every trap on the board whether anyone has
      noticed it or not, which `#981`'s own knowability note rules out and
      which is why that issue stayed open after the term was first proposed.
    * **not `sprung`, not `disabled`** -- a trap that has fired or been
      disarmed is scenery. `engine.traps.suppressed` answers both and is the
      existing reader, so this does not invent a second opinion.
    * **a printed `damage`** -- empty means `arm` had no row and fell back
      to an invented expression. `Trap.damage` deliberately stores only the
      printed value, so an empty string is "unpriced" and this returns 0
      rather than pricing a guess.
    * **the squares it covers** -- `traps.covers`, which is what the trap itself
      picks from. One stepped on is only set off from its own square, whatever it
      then hits; one with a turn of its own hits wherever it reaches. #2075.

    **A trap with its own turn is priced against staying**, so one that covers the
    room does not nail anybody to the spot. And one that takes a single creature by
    chance is shared by everybody it could take.

    **One that is stepped on goes off on the way as well**, under any part of the body,
    and one that leaves this creature alone costs it nothing. #2574.

    **Its other attacks count as well**, each when it comes. `walks` is for a move that is
    no shift: some strike at whoever walks away. #2110.

    Positive is a cost, and the weight is negative. Below 0 for getting out of reach.
    """
    from combat_engine.engine.components import Initiative, Position, Trap
    from combat_engine.engine.traps import covers, plate, sets_off

    side, here = world.get(actor, Side), _square_of(world, actor)
    body = [(x - here[0], y - here[1]) for x, y in squares(world, actor)] if here else [(0, 0)]
    trod = {(x + dx, y + dy) for x, y in (*path, dest) for dx, dy in body}
    worst = there = now = way = 0.0
    stands = set(squares(world, actor))
    would = {(dest[0] + dx, dest[1] + dy) for dx, dy in body}
    left = {sq for sq in (here, *path) if sq != dest} if walks and here else set()
    for eid, trap in world.each(Trap):
        if not trap.found or trap.sprung or trap.disabled:
            continue
        if trap.also or trap.woken_on:
            on_it, after, before = _more_of_it(world, actor, eid, stands, would, trod, left)
            way, there, now = way + on_it, there + after, now + before
        if not trap.damage and not trap.on_a_hit:
            continue
        spot = world.get(eid, Position)
        if spot is None:
            continue
        reach = plate(world, eid)
        ticks = world.get(eid, Initiative) is not None
        if not ticks and not sets_off(world, eid, actor):
            continue
        if ticks and ((trap.spares and kinds_of(world, actor) & set(trap.spares)) or (
                (trap.spares_foes or trap.aims == "enemies")
                and side is not None and side.team is not Team.PC)):
            continue
        if ticks:
            after, before = _on_its_turn(world, actor, eid, here, dest)
            there, now = there + after, now + before
        elif trap.aims != "nobody" and not trod.isdisjoint(reach):
            cost = _trap_costs(world, actor, eid)
            if trap.goes_on and side is not None:
                # Whoever walks into its reach is there for its next turn as well.
                area = covers(world, eid)
                cost += _keeps_on(world, eid, side.team) + cost * (
                    here not in area and dest in area)
            worst = max(worst, cost)
    return worst + way + there - now


def _burning(
    world: Any, actor: int, seen_by: int | None = None
) -> list[tuple[frozenset[Any], tuple[str, ...], float, tuple[float, ...]]]:
    """The room's own dangers this creature knows of and is not spared by: where each
    is, when it strikes, what one strike costs, and what ending a turn beside it costs
    by how many of its squares are there. #2153, #1998. `seen_by` is who knows of them,
    when that is not the creature they would burn.

    In hit points of its own output, like a found trap: the printed damage by its
    chance to hit, and what it leaves: the turns lost, and being easier to hit.
    """
    from combat_engine.engine.conditions import RULES
    from combat_engine.engine.query import defence
    from combat_engine.engine.rng import average, dice_or_flat
    from combat_engine.engine.types import DamageType
    from combat_engine.engine.zones import Harm

    out = []
    for eid, zone in world.zones.all():
        if not zone.hindering or not notices(world, actor if seen_by is None else seen_by, eid):
            continue
        # With nothing written on it, it burns as `Zones._burns` does.
        harm = zone.harm or Harm(("enter", "end"))
        if actor in harm.spares:
            continue
        try:
            dmg = average(dice_or_flat(zone.hindering))
            kinds = (DamageType(zone.hindering_type),) if zone.hindering_type else ()
        except ValueError:
            continue
        if harm.ongoing:
            # One that only burns on has that number in `hindering` as well.
            at_once = 0.0 if zone.hindering == str(harm.ongoing) else dmg
            dmg = at_once + harm.ongoing / T.SAVE_CHANCE
        cost = T.risked(world, actor, T.after_defences(world, actor, kinds, dmg))
        if harm.leaves and harm.until is not None:
            rules = [RULES[c] for c in harm.leaves if c in RULES]
            left = (T.Laid(when=harm.until, conditions=harm.leaves,
                           grants_ca=any(r.grants_ca for r in rules)),)
            # The turns it loses, and how much easier it is to hit meanwhile.
            cost += T.potential(world, actor) * T.denial(world, actor, left)
            cost += T.enabled(world, actor, left)
        if harm.attack is not None and harm.against is not None:
            need = defence(world, actor, harm.against) - harm.attack
            cost *= min(0.95, max(0.05, (21 - need) / 20))
        beside = tuple(
            T.risked(world, actor, T.after_defences(world, actor, kinds, float(n * harm.near)))
            for n in range(1, len(zone.squares) + 1)) if harm.near else ()
        out.append((frozenset(zone.squares), harm.when, cost, (0.0, *beside)))
    return out


def shove_burns(world: Any, shover: int, target: int, how: Any, far: int) -> dict[Any, float]:
    """What a shove of `far` squares can do with the room's dangers, by its first step.

    In hit points of the target's output, for the best way the shover has. Going in
    strikes once, and so does starting the next turn there. Below 0 where every way that
    starts so is bad for the shover. Empty with no danger it knows of. #2158.

    The target throws a save at the edge of a danger, and a good one stops it there.
    """
    from combat_engine.engine.grid import footprint, neighbours
    from combat_engine.engine.movement import cuts_corner
    from combat_engine.engine.types import Forced

    at, me = world.get(target, Position), _square_of(world, shover)
    if at is None or me is None or how is None or far <= 0:
        return {}
    dangers = _burning(world, target, shover)
    if not dangers:
        return {}
    # A friend is steered clear of it.
    sign = 1.0 if target in foes(world, shover) else -1.0
    known: dict[Any, float | None] = {}

    def inside(sq: Any) -> frozenset[int]:
        body = footprint(sq, at.size)
        return frozenset(i for i, d in enumerate(dangers) if not d[0].isdisjoint(body))

    was = inside(at.square)

    def ends(sq: Any, met: frozenset[int]) -> float:
        now = inside(sq)
        got = sum(dangers[i][2] for i in met if "enter" in dangers[i][1])
        got += sum(dangers[i][2] for i in now - was if "start" in dangers[i][1])
        got *= 1.0 - T.SAVE_CHANCE
        got -= sum(dangers[i][2] for i in was - now if "start" in dangers[i][1])
        return sign * got

    def steps(sq: Any) -> list[Any]:
        out = []
        for to in neighbours(sq):
            more = distance(to, me) - distance(sq, me)
            if (how is Forced.PUSH and more <= 0) or (how is Forced.PULL and more >= 0):
                continue
            body = footprint(to, at.size)
            if (all(world.grid.passable(s) and world.grid.occupant(s) in (None, target)
                    for s in body)
                    and not cuts_corner(world, target, footprint(sq, at.size), body)):
                out.append(to)
        return out

    def best(sq: Any, left: int, met: frozenset[int]) -> float:
        key = (sq, left, met)
        if key not in known:
            on = steps(sq) if left else []
            known[key] = (max(best(to, left - 1, met | (inside(to) - was)) for to in on)
                          if on else ends(sq, met))
        return known[key]

    return {to: best(to, far - 1, inside(to) - was) for to in steps(at.square)}


def _still_struck(world: Any, actor: int, spots: list[Any]) -> set[Any]:
    """The squares where the blow this creature is slipping away from would still land.
    Out of its reach, an interrupt makes it miss. #2703."""
    from combat_engine.engine import lost

    now = world.running[-1] if world.running else None
    row = get(now.ref) if now is not None else None
    blow = getattr(now, "trigger", None)
    if row is None or blow is None or row.action_of(now.branch) not in lost.INTERRUPTS:
        return set()
    way = getattr(getattr(blow, "result", None), "way", None) or getattr(
        getattr(blow, "blow", None), "way", None)
    # A friend sent off by the power was perhaps never aimed at.
    if way is None or actor not in {getattr(blow, "target", None), *way.among}:
        return set()
    return lost.still_reached(world, blow, actor, spots)


def _being_shoved(world: Any, shover: int) -> tuple[int, Any, int] | None:
    """Whom this creature is shoving now, how, and how many squares are left."""
    from combat_engine.engine.events import ForcedMove, Moved

    gone = 0
    for ev in reversed(world.bus.log):
        if isinstance(ev, ForcedMove) and ev.source == shover:
            return ev.target, ev.how, max(1, ev.squares - gone)
        gone += isinstance(ev, Moved)
    return None


def _walk_burns(world: Any, actor: int, dest: Any, path: Any = ()) -> float:
    """What the room's dangers cost for going to `dest`, less what they cost for staying.

    One strikes a creature once a turn. So going in, and then ending the turn in it, is
    one strike; starting the next turn there is another. Below 0 for getting out.
    """
    dangers = _burning(world, actor)
    here = _square_of(world, actor)
    if not dangers or here is None:
        return 0.0
    body = [(x - here[0], y - here[1]) for x, y in squares(world, actor)]

    def stood(at: Any) -> set[Any]:
        return {(at[0] + dx, at[1] + dy) for dx, dy in body}

    moving = world.get(actor, Movement)
    # A flier is burned where it stops and not on the way.
    over = moving is not None and moving.using == "fly"
    route = [dest] if over else [*path, dest]
    total = 0.0
    for where, when, cost, beside in dangers:
        was, now = bool(stood(here) & where), bool(stood(dest) & where)
        steps = [was, *(bool(stood(sq) & where) for sq in route)]
        entered = any(b and not a for a, b in pairwise(steps))
        struck = ("enter" in when and entered) or ("end" in when and now)
        total += cost * (struck + ("start" in when and now)
                         - ("end" in when and was) - ("start" in when and was))
        if len(beside) > 1:
            by = [len((spread(frozenset(at), 1) - at) & where)
                  for at in (stood(dest), stood(here))]
            total += beside[by[0]] - beside[by[1]]
    return total


def _enemy_zone_squares(world: Any, actor: int) -> set[Any]:
    """Every square it would hurt to stand in.

    **Was "every square a zone an enemy owns covers"**, which is wrong in both
    directions: an ally's damaging zone burns just as much and scored nothing,
    and an enemy zone that only blocks sight was priced as though it burned.
    #261.

    Asked of the row now, through `hurts`, and ownership is only the tie-breaker
    it should always have been: a zone that hurts is a bad square **whoever** put
    it there, and a zone that does not is bad only if its owner means it for you
    -- an enemy's difficult-ground or sight-blocking zone is still somewhere not
    to stand, just not for the same reason.

    **A zone this creature has not noticed is left out**, so it walks into a
    hidden snare as it would any other floor. `query.notices` answers it, once
    per creature, and every zone without a printed DC is noticed. #1388.
    """
    mine = world.get(actor, Side)
    out: set[Any] = set()
    for eid, zone in world.zones.all():
        if not notices(world, actor, eid):
            continue
        if hurts(getattr(zone, "label", "") or ""):
            out |= set(zone.squares)
            continue
        owner = getattr(zone, "owner", -1)
        theirs = world.get(owner, Side)
        if mine is None or theirs is None or theirs.team is mine.team:
            continue
        out |= set(zone.squares)
    return out


def _cover_from_enemies(world: Any, actor: int, where: Any) -> int:
    """The **least** cover a creature at `where` has from any living enemy.

    `Grid.cover(src, dst)` is the cover a target at `dst` has from an attacker at
    `src`, so this is cover the creature would enjoy, measured from each enemy in
    turn. The minimum rather than the maximum, because cover is only worth
    anything against the enemy that is actually shooting: a pillar that hides you
    from three of four is no cover at all against the fourth, and taking the
    maximum would score that square as though it were safe.
    """
    store = T.memo(world, COVER)
    key = (_round(world), actor, where)
    hit = store.get(key)
    if hit is not None:
        return hit
    worst: int | None = None
    for foe in foes(world, actor):
        for sq in squares(world, foe):
            got = int(world.grid.cover(sq, where))
            worst = got if worst is None else min(worst, got)
    store[key] = worst or 0
    return store[key]



def _undying(world: Any, target: int) -> bool:
    """Does this creature get back up when something drops it? #318."""
    from combat_engine.engine.components import Undying

    mark = world.get(target, Undying)
    return mark is not None and bool(mark.by)


def _lies_there(world: Any, foe: int, ref: str) -> bool:
    """Has it fallen, to get up again, with `ref` no way to stop it? Then the blow is
    wasted. #2690."""
    return (_undying(world, foe) and (body := world.get(foe, Health)) is not None
            and body.hp <= 1 and is_(world, foe, Condition.UNCONSCIOUS)
            and not _finishes(world, foe, ref))


def burned(world: Any, action: Action) -> float:
    """What burning a body before it gets up is worth: what a fire attack that ends it
    is. #2690."""
    return (sum(T.output(world, t) for t in action.targets)
            if action.kind == "burn_body" else 0.0)


def _finishes(world: Any, target: int, ref: str) -> float:
    """How much capacity ending an undying creature would remove, or 0. #318.

    Zero unless the target has declared `Undying` **and** this row deals one of
    the damage types that finishes it. A row that cannot finish it is worth
    nothing against a body at 0 hit points: it drops it again and it still gets
    up, which is exactly what forty rounds of a fight looked like.

    The figure is the creature's threat-weighted durability **at full**, not what
    is left of it, because what is being removed is the creature -- it is about to
    stand up with its hit points back. That is the one place in this term where a
    maximum is the honest denominator.
    """
    from combat_engine.engine.components import Undying

    mark = world.get(target, Undying)
    if mark is None or not mark.by:
        return 0.0
    if not (set(T.row_types(ref)) & set(mark.by)):
        return 0.0
    health = world.get(target, Health)
    return float(health.max_hp) if health is not None else 0.0


def _finishers(world: Any, actor: int, foe: int) -> list[tuple[int, Any]]:
    """The attacks our side still has that can end this foe for good, and whose. #2292."""
    from combat_engine.engine.components import Powers

    team = world.need(actor, Side).team
    return [(who, p) for who, side in world.each(Side)
            if side.team is team and alive(world, who) and not _is_down(world, who)
            and (known := world.get(who, Powers)) is not None
            for ref in known.known
            if (p := get(ref)) is not None and p.action is not ActionType.NONE
            and _is_attack(ref) and known.available(ref) and _finishes(world, foe, ref)]


def kept_to_finish(world: Any, actor: int, action: Action) -> float:
    """What using this attack now takes from the chance to end a foe that gets up. #2292.

    Such a foe only stays down for a few kinds of damage. With several attacks of those
    kinds left, the chance that one of them lands is one minus all of them missing. An
    attack used early lowers that, and is charged the difference, in what the foe is
    worth. With an at-will of the right kind there is always another try, so no charge.
    """
    row = get(action.ref) if action.ref else None
    if row is None or row.usage is Usage.AT_WILL or world.get(actor, Side) is None:
        return 0.0
    cost = 0.0
    for foe in foes(world, actor):
        if not _undying(world, foe) or not _finishes(world, foe, action.ref):
            continue
        if foe in action.targets and (T.expected_vs(world, actor, action.ref, foe)
                                      >= float(T.effective_hp(world, foe))):
            continue  # this is what it was kept for
        left = _finishers(world, actor, foe)
        if any(p.usage is Usage.AT_WILL for _, p in left):
            continue
        miss = 1.0
        for who, p in left:
            if (who, p.ref) != (actor, action.ref):
                miss *= 1.0 - (p.hit_chance(world, who, foe) or 0.0)
        mine = row.hit_chance(world, actor, foe) or 0.0
        cost += T.output(world, foe) * miss * mine
    return cost


def called_in(world: Any, actor: int, action: Action) -> float:
    """What the creatures this brings in would take from the enemy. #2031.

    Their blows are counted against the enemies who stand, one as likely as another.
    Nothing if the last use brought nobody: "no more than three" is known to the row alone.
    """
    from combat_engine.engine.events import PowerUsed, Summoned

    if not action.ref or not T.may_call(action.ref):
        return 0.0
    came = False
    for ev in reversed(world.bus.log):
        if isinstance(ev, Summoned) and ev.actor == actor:
            came = True
        elif isinstance(ev, PowerUsed) and ev.actor == actor and ev.power == action.ref:
            if not came:
                return 0.0
            break
    up = [f for f in foes(world, actor) if alive(world, f) and not _is_down(world, f)]
    if not up:
        return 0.0
    team = world.need(actor, Side).team
    who, paid = T.called(world, actor, action.ref)
    harm = sum(best * T.lasts(world, team, left) for best, left in who)
    if not harm:
        return 0.0
    # Some pay for the call with their own hit points.
    return max(0.0, sum(T.risked(world, f, harm) for f in up) / len(up)
               - T.risked(world, actor, paid))


def lent_blows(world: Any, actor: int, action: Action) -> float:
    """What the attacks this hands to an ally take from the enemy, for the best ally. #2020.

    An ally counts who can make that attack from where it stands.
    """
    if not action.ref or not T.may_lend(action.ref):
        return 0.0
    ours = {a for a in allies(world, actor)
            if a != actor and alive(world, a) and not _is_down(world, a)}
    named = [t for t in action.targets if t in ours]
    against = [t for t in action.targets if t in foes(world, actor)]
    row = get(action.ref)
    got = []
    for mate in named or sorted(ours):
        worth = 0.0
        for ref, sure, extra_hurt, on_hit, on_miss in T.lent(
                world, actor, action.ref, mate, bool(named), action.branch):
            blow = get(ref)
            reach = candidates(world, mate, blow) if blow is not None else []
            best = 0.0
            for foe in set(against or reach) & set(reach):
                if not alive(world, foe) or (_is_down(world, foe) and not _undying(world, foe)):
                    continue
                lands = T.chance(world, mate, foe, blow)
                lands = 1.0 if lands is None else lands
                more = min(0.95, lands + sure / 20) if lands else 0.0
                # Counted as the ally's own turn would count it.
                took = T.taken_from(world, mate, ref, foe) * (more / lands if lands else 1.0)
                best = max(best, min(T.output(world, foe),
                                     took + T.risked(world, foe, more * extra_hurt)))
            if against and row is not None and row.attack is not None:
                hit = T.chance(world, actor, against[0], row)
                hit = 1.0 if hit is None else hit
                best *= hit * on_hit + (1.0 - hit) * on_miss
            worth += best
        got.append(worth)
    # Aimed at several it is each of theirs, and else the one it picks.
    return (sum(got) if named else max(got)) if got else 0.0


def _aimed(world: Any, actor: int, action: Action) -> list[tuple[int, float]]:
    """Who this would hit, and how much of its worth it does from here.

    A row that attacks inside its body can name nobody, or name only its user, and
    was then paid nothing for the blow. It is paid for the nearest enemy. #2006.
    """
    from combat_engine.engine.query import distance_between

    named = [(t, 1.0) for t in action.targets]
    p = get(action.ref) if action.ref else None
    if (p is None or p.attack is not None or any(t != actor for t in action.targets)
            or T.row_damage(world, actor, action.ref) <= 0):
        return named
    near = min(((distance_between(world, actor, t), t) for t in foes(world, actor)
                if alive(world, t)), default=None)
    if near is None:
        return named
    share = T.lands_from(world, actor, action.ref, near[0])
    return [(near[1], share)] if share > 0 else []


def doctrine_features(
    world: Any, encounter: Encounter, actor: int, action: Action
) -> dict[str, float]:
    """The three doctrine axes, as a flat dict beside `policy.features`."""
    f: dict[str, float] = {}
    mine = world.get(actor, Side)
    here = _square_of(world, actor)

    # **The wizard was charging, and the look-ahead was not what paid for
    # it.** `#293`'s stop condition is *"the wizard should keep charging zero
    # times -- if the wizard starts charging, the term has gone too far"*, and
    # once `scorecard --roles` could read it the party controller came in at
    # 20.8% of charges offered at level 1 and 17.0% at level 5.
    #
    # **The derived term was innocent, and checking that is what found the real
    # payer.** `best_from`'s charge step is already gated: `charge_reach`
    # returns 0 for a creature failing `fights_in_melee`, and the wizard fails
    # it -- measured, `charge_reach(wizard) == 0`. So gating `reach_gained` on
    # `fights_in_melee`, which was the obvious fix and which this function's own
    # `takes_flank` note is the precedent for, would have been **inert**: the
    # branch is already dead for exactly the creature in question.
    #
    # What pays is `policy.features`' flat `is_charge = 6.0`, which fires for
    # any charge by anybody. That is a hand-set constant and `#314`'s
    # territory, so this is not a scale problem of the derived currency -- it
    # is a flat term that was never scoped.
    #
    # Set for the action, not for a destination, because a charge is a kind of
    # action rather than a square.
    if action.kind == "charge" and not fights_in_melee(world, actor):
        f["charge_without_melee"] = 1.0

    swapped = _swaps_to(world, actor, action)
    # -- threat removal, in rounds: hit points and control in one currency ----
    removed = 0.0
    worse_off = 0.0
    blind = mindless(world, actor)
    if action.ref:
        arm = (action.weapon, action.branch) if action.weapon or action.branch else None
        how = "charge" if action.kind == "charge" else ""
        for t, share in _aimed(world, actor, action):
            sort = T.sort_of(world, action.ref, t)
            laid = T.row_effects(world, actor, action.ref, arm, sort)
            theirs = world.get(t, Side)
            health = world.get(t, Health)
            if theirs is None and health is not None and health.hp > 0:
                # A trap stands on no side. #2076.
                part = min(1.0, T.expected_vs(world, actor, action.ref, t, arm=arm)
                           / T.effective_hp(world, t))
                lands = T.chance(world, actor, t, get(action.ref), arm)
                removed += share * (trap_threat(world, actor, t) * part - trap_answers(
                    world, actor, t, 1.0 if lands is None else lands, part))
            if mine is None or theirs is None or not alive(world, t):
                continue
            if health is None:
                continue
            # **One signed loop, in hit points, for every creature the row names.**
            # Camille's call, and it replaces nine terms: `threat_removed`,
            # `threat_conceded`, `ca_conceded`, `party_enabled`, `self_harm`,
            # `allies_caught`, `enemies_caught`, `target_damage_taken` and
            # `targets_bloodied`. Catching an ally now costs exactly what catching an
            # enemy earns, measured the same way, so there is no deterrent constant
            # to outbid and nothing to keep in step.
            #
            # The thing a flat `allies_caught` could not express at all: a row that
            # **dazes** an ally costs that ally's own output for the duration, which
            # is `taken_from`'s control half pointed at my own side. At -7.0 a
            # blast that disabled the party's best attacker cost the same as one
            # that tickled its worst.
            ours = theirs.team is mine.team
            budget = T.output(world, t)
            got = T.taken_from(world, actor, action.ref, t, arm, how) if health.hp > 0 else 0.0
            # A mindless creature sees the wound and not the rounds after it, so
            # it is given the same plain figure: hit points knocked off now.
            if budget <= 0 or blind:
                # **A creature that deals no damage is not free to destroy.** This used
                # to `continue`, so a target whose `output` is zero contributed neither
                # cost nor benefit -- and a familiar's output *is* zero, it owns no
                # attack. Measured consequence: the party aimed 20 attacks at its own
                # side across twelve level-10 fights for 176 hit points, and the
                # majority landed on the familiar -- 43 of 47 in one fight, 24 of 28 in
                # another. It was exactly free, so the blast took it every time.
                #
                # Priced at the hit points actually destroyed instead, which is the
                # floor under any target: killing something is worth at least the
                # something. Still small, so a familiar does not outrank an enemy -- it
                # just stops being worth nothing.
                got = (T.takes_off(world, actor, action.ref, t, arm, how)
                       if health.hp > 0 else 0.0)
            # **An undying creature, and the blow that would drop it.** #318.
            # Damage above 0 sticks normally, so an ordinary swing at a healthy
            # troll wears it down and is priced as such. The blow that *reduces it
            # to 0* is the one the clause is about: a finisher removes the creature
            # and anything else resets it to 1 and it stands up with ten. So that
            # blow is worth the whole creature or it is worth nothing, and nothing
            # is why three of 24 level-10 fights ran to the 40-round cap with the
            # party healthy and the troll on 2 of 109.
            #
            # Read off a declared `Undying`, not guessed: the row implementing the
            # clause now says so, and a policy cannot read a body.
            if _undying(world, t) and not blind:
                dealt = T.expected_vs(world, actor, action.ref, t, arm=arm, how=how)
                if dealt >= float(T.effective_hp(world, t)):
                    got = budget if _finishes(world, t, action.ref) else 0.0
            # An effect that makes a creature easier to hit does not reduce its own
            # damage, so `taken_from` cannot see it. Pointed at an enemy this is the
            # party's extra damage; pointed at one of ours it is the enemy's, because
            # `enabled` sums the output of everyone *not* on the target's team. Same
            # call, correct sign on both sides, which is why handing an ally combat
            # advantage against itself now costs something.
            # A foe who is down already isn't worth holding or shoving. Camille, #328:
            # *"Enemies using attacks should not take downed PCs into their calculations
            # at all."*
            fallen = not ours and _is_down(world, t) and not _undying(world, t)
            if not blind and not fallen:
                got += T.enabled(world, t, laid)
            # **A shove is the one thing here that is signed by geometry, not side.**
            # See `shove_value`: the same push is good or bad depending on where the
            # creature it wants is standing, and `denial` scores both at zero.
            shoved = 0 if swapped else T.row_push(world, actor, action.ref, arm, sort)
            if shoved and not fallen:
                worse_off += shove_value(world, t, shoved) * (-1.0 if ours else 1.0)
                # Into a fire, or a friend out of one, if it hits. #2158.
                burns = shove_burns(world, actor, t, T.row_shoves(
                    world, actor, action.ref, arm, sort), shoved)
                if burns:
                    lands = T.chance(world, actor, t, get(action.ref), arm, how)
                    got += (max(burns.values()) * (1.0 if lands is None else lands)
                            * (-1.0 if ours else 1.0))
            got *= share
            removed += -got if ours else got
        if not blind:
            removed += splash(world, actor, action) + lent_blows(world, actor, action)
    came = called_in(world, actor, action)
    removed += came
    removed += (freed(world, actor, action) + steadied(world, actor, action)
                + burned(world, action))
    if not blind:
        removed -= sets_a_trap_off(world, actor, action)
    if action.kind == "charge" and removed > 0 and not blind:
        removed *= gets_by(world, actor, action)    # Stopped on the way, it hits nobody.
    if removed:
        f["hp_swing"] = removed
    if worse_off:
        f["shoved_from_prey"] = worse_off
    if not blind and action.dest is not None and (gone := lets_go(
            world, actor, action, action.dest)):
        f["hold_lost"] = gone
    if _lets_it_act(world, encounter, actor, action):
        f["reach_gained"] = T.potential(world, actor)
    # **What spending a daily costs on top of what it does.** Scaled by the row's own
    # worth, so a daily that would swing 40 hit points is held back harder than one
    # that would swing 5 -- which a flat -3.0 could not say.
    stance = stance_value(world, actor, action.ref)
    if not stance and guards(world, actor, action):
        stance = T.kept_off(world, actor, action.ref)
    if (is_stance(world, actor, action.ref) and not running(world, actor, action.ref)
            and (now := world.effects.stance_of(actor)) is not None):
        stance -= T.risked(world, actor, mended(world, actor, now.by or now.label, actor))
    if not blind:
        stance += (later_blows(world, actor, action) + lifted_blows(world, actor, action)
                   + guarded_inside(world, actor, action))
    if (cost := bled(world, actor, action)):
        stance = (cost - T.kept_off(world, actor, action.ref) if action.kind == "drop"
                  else stance - cost)
        f["is_drop"] = 0.0
        if stance <= 0:
            f["is_power"] = 0.0         # The flat would still sell it.
    if stance:
        f["stance_gain"] = stance
    if action.kind == "power" and is_shape(world, actor, action.ref):
        f["reach_gained"] = shape_gain(world, actor, action.ref)
    if action.ref and removed + stance > 0:
        spending = get(action.ref)
        if spending is not None and spending.usage is Usage.DAILY:
            held = reserved(world, actor, removed + stance)
            if held:
                f["reserve_cost"] = held
        if kept := kept_to_finish(world, actor, action):
            f["reserve_cost"] = f.get("reserve_cost", 0.0) + kept

    # -- position, at the square this action would leave us in ---------------
    dest = swapped or (action.dest if action.dest is not None else here)
    if world.grid.doors and action.kind in ("door", "force_door", "open_lock"):
        # That `dest` is the door. Nobody goes anywhere. #2300.
        dest = here
    if dest is not None and here is not None:
        near = foes(world, actor)
        if near and fights_in_melee(world, actor):
            # **Only where a flank is worth something to *this* action.** `dest`
            # falls back to the square the creature already occupies, so scoring
            # this on every action gave a flat bonus for *standing* in a flank --
            # including for ending the turn. Measured over 20 fights at level 5,
            # the chosen actions it fired on were `end` 116 times against `move`
            # 30, so the commonest thing it rewarded was passing the turn, which
            # is the one action a flank cannot help.
            #
            # Two cases where it genuinely pays, and nothing else:
            #   - moving into a flank, which is the behaviour being bought;
            #   - attacking a creature this creature is flanking, which is the
            #     +2 actually being spent.
            if dest != here:
                took = any(_would_flank(world, actor, dest, e) for e in near)
                f["takes_flank"] = float(took)
                # Only when the flank is not already there to be taken: a square
                # that flanks *and* sets one up would otherwise be paid twice for
                # the same step, and the doctrine calls setting one up "nearly as
                # good as flanking" -- which is less good, not additional.
                if not took:
                    f["sets_up_flank"] = float(sets_up_flank(world, actor, dest))
            elif action.targets and _is_attack(action.ref):
                # Gated on the row declaring an attack, because the +2 is a bonus
                # *to an attack roll*. Without that a `hide` aimed at a flanked
                # creature collected it, which is the same leak as `end` on a
                # smaller scale.
                f["takes_flank"] = float(
                    any(t in near and flanked_by(world, t, actor)
                        for t in action.targets)
                )
            f["becomes_flanked"] = float(_would_be_flanked(world, actor, dest))
            before = _cover_from_enemies(world, actor, here)
            after = _cover_from_enemies(world, actor, dest)
            if after != before:
                f["cover_change"] = float(after - before)
        if dest != here:
            # Only for a square we are not already standing in. Charging the
            # creature for the zone it is stuck in would penalise every action
            # equally and change no decision, while looking like it did.
            f["into_enemy_zone"] = float(dest in _enemy_zone_squares(world, actor))
            f["into_difficult"] = float(dest in world.difficult(actor))
            # **What stepping into a trap is worth, derived rather than
            # chosen.** `#981`: the policy searches *for* traps -- `#1016`
            # put nine mentions in this package -- and could not price
            # walking into one, so a creature stepped onto an armed trap for
            # free against `into_difficult: -0.2` for inconvenient footing.
            #
            # **Priced through `risked`, so this satisfies `#314` instead of
            # waiting for it.** The figure is the trap's printed damage put
            # through the same health-share currency `conceded` uses, which
            # is what `#314` asks of a new term; `into_enemy_zone: -0.6` and
            # `into_difficult: -0.2` beside it are numbers somebody picked.
            #
            # **Only a trap the party has FOUND**, which is the whole of
            # `#981`'s knowability note -- DMG2 says *"terrain they know
            # about"* twice, so this is not omniscience. `Trap.found` is the
            # bit `#1016`/`#959` added and without it this term would make
            # every creature dodge every trap on the board, armed or not,
            # seen or not.
            hazard = _hazard_at(
                world, actor, dest, action.path,
                action.kind in ("move", "run", "charge")) + _walk_burns(
                world, actor, dest, action.path) + _falls(world, actor, dest, action.path)
            if hazard:
                f["into_hazard"] = hazard
            # **What the move costs and what it buys, in one currency.** Both are
            # shares of a side's health, so they are directly comparable and the
            # trade is arithmetic rather than a pair of hand-set constants.
            # A swap walks past nobody.
            giving = [] if swapped else provokers(world, actor, action)
            if giving:
                f["threat_conceded"] = conceded(world, actor, giving)
            # Only while the attack is still to come. A charge is the attack, and a
            # second move is paid for with it. #2084.
            # A friend who is down can be helped instead of the blow, or besides. #2627.
            gained = (helped_from(world, encounter, actor, dest, best_from(world, actor, dest))
                      - helped_from(world, encounter, actor, here, best_from(world, actor, here)))
            blow = helped_from(world, encounter, actor, dest,
                               best_from(world, actor, dest, charge=False))
            if blow > 0:
                # There it can do that this turn, and from here perhaps not. #2626.
                gained = max(gained, blow - helped_from(
                    world, encounter, actor, here, best_now(world, actor)))
            if swapped:
                # A friend is moved as well. What it loses counts and what it gains does
                # not: a wizard hits harder from the front and should not be put there.
                mate = action.targets[0]
                if mate not in foes(world, actor):
                    gained += min(0.0, best_from(world, mate, here)
                                  - best_from(world, mate, dest))
            if _uses_the_attack(world, encounter, actor, action):
                # The small action is still there after it, and a friend may be too far off.
                gained = (helped_from(world, encounter, actor, dest, main=False)
                          - helped_from(world, encounter, actor, here, main=False))
            if giving and gained > 0 and not blind:
                # A hit on the way may leave it standing there, with what it can do there.
                left, short = 1.0, 0.0
                spent = _uses_the_attack(world, encounter, actor, action)
                for lands, at in stops(world, actor, action, giving):
                    if not spent:
                        short += left * lands * max(0.0, helped_from(
                            world, encounter, actor, at, best_from(world, actor, at))
                            - helped_from(world, encounter, actor, here,
                                          best_from(world, actor, here)))
                    left *= 1 - lands
                gained = left * gained + min(gained, short)
            if not blind and not swapped:
                gained += pins(world, actor, dest) - pins(world, actor, here)
            if gained:
                f["reach_gained"] = gained

    # **Running hands every enemy combat advantage, and -3.0 could not say how
    # many.** #314's clearest conversion: `is_run` is one number whether two
    # enemies gain the +2 or five do, and `threat_conceded` right above is
    # explicitly per-enemy for exactly this reason. Two agents reading two
    # different level-10 fights independently found three monsters running on round
    # one and handing the whole party combat advantage for a round; the party made
    # 23 rolls at advantage in one of those round ones.
    #
    # Priced as a tenth of a free swing from each of them, because +2 on a d20 is
    # two twentieths of the die and `conceded` already values a whole swing in the
    # currency this needs -- a share of the runner's own hit points. So the figure
    # moves with *who* gains it, which is the whole point.
    if action.kind == "run":
        gaining = [e for e in foes(world, actor) if alive(world, e)]
        if gaining:
            f["ca_conceded"] = conceded(world, actor, gaining) * 0.1
        # **The other printed cost, and it is no longer a constant.**
        # `WEIGHTS["is_run"]` was -1.0 standing for "the -5 to the runner's
        # attack rolls", which was the right thing to price and the wrong
        # shape to price it in: the -5 is a live modifier since #669, and
        # `i1695x1` softens it to -2 while `f2165` waives it. A flat figure
        # scores a character holding either as paying full price, which is
        # backwards for an item whose whole purpose is to make running
        # cheaper.
        #
        # 1.0 at the printed figure, so an ordinary creature is scored
        # exactly as before and only the rows that change the penalty move.
        # The same reasoning that replaced the flat -5.0 provocation with
        # `threat_conceded`, one step smaller: this scales with the
        # *penalty* and not yet with the runner. #683.
        from combat_engine.engine.actions import RUN_PENALTY
        from combat_engine.engine.resolve import _mods as read_mods

        paid = max(0, RUN_PENALTY - read_mods(world, actor, "run_softened", {}))
        # **Always set when running, not only when it differs.** Setting it
        # conditionally was the first version and it deleted the price
        # altogether for the ordinary creature -- the feature was absent, so
        # the weight multiplied nothing and a run became free. The whole
        # point is that 1.0 reproduces the old constant.
        f["run_penalty"] = paid / RUN_PENALTY

    # **The other way a swing is conceded, and the commoner one.** A ranged or area
    # row used with somebody standing over you hands *each* of them an attack, and
    # `provokes_now` charges a flat -5.0 for it however many there are. Priced here
    # per enemy, the same way the movement case is, so firing next to three costs
    # three times firing next to one.
    if action.ref and not f.get("threat_conceded"):
        p = get(action.ref)
        if p is not None and provokes_for(
                world, actor, p, action.branch, action.augment):
            standing = not_refused(world, actor, p.ref, watchers(world, actor))
            if standing:
                f["threat_conceded"] = conceded(world, actor, standing)

    # **Would this land on me?** An area attack centred near the caster catches it,
    # and nothing in `policy.features` can see that.
    if action.ref and actor in action.targets and _is_attack(action.ref):
        health = world.get(actor, Health)
        if health is not None and health.hp > 0:
            mine_dmg = T.row_damage(world, actor, action.ref)
            if mine_dmg > 0:
                f["self_harm"] = min(1.0, mine_dmg / health.hp)

    # **Is this already running?** An effect labelled with the row's own ref is
    # already on the creature, so casting it again buys nothing. `Effect.label` is
    # prefixed with the ref that laid it, which is what makes this readable.
    on_myself = action.ref and (not action.targets or tuple(action.targets) == (actor,))
    if on_myself and action.kind != "drop" and running(world, actor, action.ref):
        f["already_on"] = 1.0

    # -- healing --------------------------------------------------------------
    helped = action.kind == "use_second_wind"
    slow = action.kind == "power" and regenerates(action.ref)
    if helped or slow or (action.ref and heals(action.ref)):
        given = 0.0
        wasted = 0.0
        dying = 0.0
        # **Hit points of output put back, which is the mirror of `T.risked`.** #314.
        # This used to be `missing / party_pool` -- a share of how much room there
        # was to heal, which is not what a heal buys and could not be compared with
        # an attack at all. A heal of `h` hit points restores `output(t) * h / effHP`
        # of that creature's future damage, exactly as taking `h` risks it. So the
        # fighter and the wizard come out different, which Camille's original note
        # wanted, and for the right reason: it is the output behind the hit points
        # that differs, not the pool they belong to.
        #
        # `h` is a surge's worth, which is what nearly every such row grants and the
        # only figure available without running the row -- `heals()` is a body grep,
        # not a damage line. Capped by the room available, so a top-up on a healthy
        # creature is worth what it actually restores and not what the row could do.
        for t in action.targets or ((actor,) if slow else ()):
            health = world.get(t, Health)
            if health is None:
                continue
            theirs = world.get(t, Side)
            if mine is not None and theirs is not None and theirs.team is not mine.team:
                continue
            missing = max(0, health.max_hp - health.hp)
            # A friend has one second wind a fight. Not for a scratch. #1065.
            if missing == 0 or (helped and not health.bloodied and health.hp > 0):
                wasted += 1.0
                continue
            back = (T.risked(world, t, mended(world, actor, action.ref, t))
                    if slow and not running(world, t, action.ref) else 0.0)
            given += back
            if slow and not heals(action.ref):
                wasted += back <= 0
                continue
            odds = passes(world, actor, t, FIRST_AID_WIND_DC, "second wind") if helped else 1.0
            got = float(min(missing, surge_value(world, t)))
            # Healing starts from 0, so all of it counts on one who is down. #324.
            given += odds * (T.once_up(world, t, got) if health.hp <= 0
                             else T.risked(world, t, got))
            if (risk := T.near_death(world, t)) > 0:
                given += odds * risk * T.a_death(world, t)
            elif health.hp <= 0 or health.bloodied:
                dying += odds
        if slow and not given and not heals(action.ref):
            f["is_power"] = 0.0         # It mends nobody, and the flat would still sell it.
        if slow and given and is_stance(world, actor, action.ref):
            # The flat for giving up a stance is there to outweigh the flat for a power,
            # and this one gets none. `stance_gain` has what the old one did.
            f["swaps_stance"] = 0.0
        if given:
            f["healing_given"] = given
        if wasted:
            f["healing_wasted"] = wasted
        if dying:
            f["heals_the_dying"] = dying
    return f


#: An Intelligence this low, and the creature may not plan ahead. A 2 is an
#: ordinary beast, and those hunt in packs. #1882.
MINDLESS = 1

#: Everything a mindless creature may weigh: what an action does as it is taken,
#: and which enemy is nearest. **Any other weighted feature is dropped before the
#: sum**, so no training can teach it to plan ahead, and a feature added later is
#: off for it until somebody adds the name here. Left out on purpose: what a
#: square is good for, what the enemy or an ally does next, bracing, hiding,
#: waiting, and saving a power for a later fight.
NOW = frozenset({
    "is_power", "augment_cost", "is_end", "is_move", "is_stand", "is_escape",
    "is_second_wind", "is_open_lock", "is_door", "is_force_door",
    "is_move_zone", "is_move_conjuration",
    "is_close_conjuration", "is_conjuration_attack", "is_crawl",
    "is_coup_de_grace", "targets", "closes_distance", "nearest_enemy", "is_wield",
    "wield_reaches", "is_load", "load_buys_a_shot", "run_penalty",
    "is_action_point", "ap_grant", "is_shift", "is_charge", "is_sustain",
    "is_drop", "is_release_grab", "is_item", "is_pick_up", "pick_up_disarmed",
    "is_search", "inert_wastes_action", "is_instinctive", "is_command",
    "swaps_stance", "hp_swing", "self_harm", "party_enabled", "threat_conceded",
    "ca_conceded", "already_on", "inert_costs_turn", "into_enemy_zone",
    "into_difficult", "into_hazard", "charge_without_melee", "healing_given",
    "healing_wasted", "heals_the_dying",
})

#: What those are worth to a mindless creature. **A copy, on purpose**: training
#: rewrites the table everybody else reads, and must not reach these. #1924.
FIXED: dict[str, float] = {
    "is_power": 6.0, "augment_cost": -3.0, "is_end": 0.001, "is_move": -1.0,
    "is_stand": 3.0, "is_escape": 2.5, "is_second_wind": 0.0, "is_open_lock": 0.0,
    "is_door": 0.0, "is_force_door": 0.0,
    "is_move_zone": 0.0, "is_move_conjuration": 0.0, "is_close_conjuration": 0.0,
    "is_conjuration_attack": 6.0, "is_crawl": 0.0, "is_coup_de_grace": 6.0,
    "targets": 0.0, "closes_distance": 2.0, "nearest_enemy": -0.1, "is_wield": -4.0,
    "wield_reaches": 9.0, "is_load": -4.0, "load_buys_a_shot": 9.0, "run_penalty": -1.0,
    "is_action_point": 4.0, "ap_grant": 1.0, "is_shift": -0.5, "is_charge": 6.0,
    "is_sustain": 3.0, "is_drop": -2.0, "is_release_grab": -2.0, "is_item": 1.0,
    "is_pick_up": -5.0, "pick_up_disarmed": 12.0, "is_search": 1.0,
    "inert_wastes_action": -0.5, "is_instinctive": 5.0, "is_command": 6.0,
    "swaps_stance": -8.0, "hp_swing": 1.0, "self_harm": 0.0, "party_enabled": 0.0,
    "threat_conceded": -1.0, "ca_conceded": -1.0, "already_on": -4.0,
    "inert_costs_turn": -6.0, "takes_flank": 0.6, "into_enemy_zone": -0.6,
    "into_difficult": -0.2, "into_hazard": -1.0, "charge_without_melee": -6.0,
    "healing_given": 1.0, "healing_wasted": -1.0, "heals_the_dying": 2.0,
}


def mindless(world: Any, actor: int) -> bool:
    """Is this creature barred from planning ahead? Read off its stat block.

    Camille, 2026-12-22: *"At minimum, I'm thinking if we have some lookahead
    functionality that mindless monsters are prohibited from planning ahead."*

    A creature with no scores printed is not mindless: unknown is not 1.
    """
    from combat_engine.engine.components import Stats
    from combat_engine.engine.types import Ability

    stats = world.get(chooser(world, actor), Stats)
    return stats is not None and stats.score(Ability.INT) <= MINDLESS


def nearest_only(world: Any, actor: int, options: list[Action]) -> list[Action]:
    """Drop every attack that misses out the nearest enemy it could attack. #1926.

    Camille, 2026-12-22: *"mindless zombies attacking the nearest thing"*.

    Nearest **of those it can attack now**: somebody closer that no attack
    reaches does not stop it, and nor does somebody already down while another
    is standing. Which attack it uses is still scored, and so is
    which of two equally near, where `act`'s own tie-break keeps a seed the same.
    """
    # The fallen are in it on purpose, unlike in `foes`: an attack on one has to be seen
    # here to be dropped below. #2205.
    prey = {e for e in enemies(world, actor) if alive(world, e)}
    aimed = {id(a): got for a in options
             if (a.kind == "charge" or _is_attack(a.ref))
             and (got := prey.intersection(a.targets))}
    if not aimed:
        return options
    can = set().union(*aimed.values())
    up = {e for e in can if (h := world.get(e, Health)) is not None and h.hp > 0}
    far = {e: distance_between(world, actor, e) for e in up or can}
    near = {e for e, d in far.items() if d == min(far.values())}
    return [a for a in options if id(a) not in aimed or aimed[id(a)] & near]


#: Action kinds that put the creature in a new square.
#: The kinds `act` prunes before scoring. **`charge` is deliberately not one.**
#:
#: Pruning exists because `legal` offers ~210 destinations and scoring all of them is
#: where a turn's cost is. A charge is not a destination -- it is a destination *plus
#: an attack* -- and `worth_standing` ranks destinations, so it cannot tell "move here"
#: from "charge here and swing". Charges therefore competed with plain moves for the
#: same 16 slots and lost: **326 of 380 decisions that offered a charge had every one
#: of them pruned away**, 75 of 730 options surviving, and the best discarded charge
#: scored a median 11.54 against a `KEEP` list full of squares worth less.
#:
#: That is also why 915ed93 cut the charge rate while raising the offer count: more
#: charge options, same 16 slots, more of them thrown out. And why the four scoring
#: shapes tried in #265 all failed to move it -- the scorer never saw the action.
#:
#: Exempting them costs almost nothing: a median of 2 charge options per decision and
#: at most 5, against the ~210 the prune is actually for.
_STEPS = ("move", "run", "shift", "teleport")

#: Actions that are only ever part of something longer.
HALVES = frozenset({"sheathe", "let_go", "shield_off", "shield_on"})

#: How many destinations survive pruning. 16 against the ~210 `legal` offers, which
#: is where the cost of a turn actually is.
KEEP = 16
#: And how many that give nobody a swing are weighed beside them. #2390.
SAFE = 3

#: More squares than any reach, for an enemy behind a wall.
FAR = 1000


def best_reach(world: Any, actor: int) -> int:
    """How far this creature's longest usable attack reaches."""
    from combat_engine.engine.components import Powers

    known = world.get(actor, Powers)
    if known is None:
        return 1
    far = 1
    for ref in T.swings(world, actor):
        p = get(ref)
        if p is None or p.attack is None or p.reach is None:
            continue
        if known.available(ref):
            far = max(far, T.how_far(world, actor, p))
    return far


def melee_reach(world: Any, eid: int) -> int:
    """How far this creature's longest **melee** attack reaches.

    Not `best_reach`, which takes the longest of anything including a bow. A reach
    weapon is the case this exists for: standing two squares from something that
    reaches one means attacking without being attacked back, and the scorer could
    not see that square because `worth_standing` discarded it.
    """
    from combat_engine.engine.components import Powers

    known = world.get(eid, Powers)
    if known is None:
        return 0
    far = 0
    for ref in T.swings(world, eid):
        p = get(ref)
        if p is None or p.attack is None or p.reach is None:
            continue
        if p.reach.kind == "melee" and known.available(ref):
            far = max(far, T.how_far(world, eid, p))
    return far


def close_reach(world: Any, eid: int) -> int:
    """How far a close burst or blast of this creature's would catch something.

    Camille's point: **every square from which a close attack could hit an enemy
    should be evaluated.** A close burst 3 is not a melee attack -- it wants space --
    but nor is it a ranged one, and the kiting band computed off the longest *ranged*
    row would throw away every square the burst could actually be used from.
    """
    from combat_engine.engine.components import Powers

    known = world.get(eid, Powers)
    if known is None:
        return 0
    far = 0
    for ref in known.known:
        p = get(ref)
        if p is None or p.attack is None or p.reach is None:
            continue
        if p.reach.kind in ("close_burst", "close_blast") and known.available(ref):
            far = max(far, p.reach.size)
    return far


def shove_value(world: Any, target: int, pushed: int) -> float:
    """Signed squares a shove puts between `target` and the creature it wants.

    **Forced movement is the only rider whose value can be negative**, and the
    policy could not say so. `denial` prices a shove through `per_round` from the
    landing square, which asks "can it still reach *somebody*" -- and the answer
    is yes from either square, so the good shove and the harmful one both scored
    exactly `+0.000`. Measured, a push of 2 with the ally four squares off:

        defender interposed        enemy-to-ally 5 -> 7    denial +0.000
        enemy already past it      enemy-to-ally 3 -> 1    denial +0.000

    Nothing about the row changes between those lines; only the geometry does.
    #247.

    **Whose safety counts is not a new judgement.** It is `aim` below, asked of
    the enemy: the creature it would walk at is the one worth keeping it away
    from, by the same threat-per-hit-point rule the approach already uses. So a
    defender shoving a brute off the wizard scores positive and shoving it
    *toward* the wizard scores negative, without anybody having to define "the
    squishy one".

    Zero when the shove is blocked, when the enemy wants nobody, or when the row
    shoves nothing -- all of which are "this tells us nothing" rather than "this
    is bad".
    """
    from combat_engine.engine.grid import distance

    if pushed <= 0:
        return 0.0
    prey = aim(world, target)
    if prey is None:
        return 0.0
    here = world.get(target, Position)
    there = T.landing(world, target, pushed)
    at = world.get(prey, Position)
    if here is None or at is None or there is None or there == here.square:
        return 0.0
    return float(distance(there, at.square) - distance(here.square, at.square))


def aim(world: Any, actor: int) -> int | None:
    """Which enemy an approach should head *for*. Camille's rule.

    Threat per hit point: what the creature would do in a round once it has closed,
    over what it costs to remove. The highest ratio is the one worth walking at.

    **`worth_standing` had no notion of a target at all.** Every square was ranked by
    the distance to the *nearest* enemy, so a creature crossing the board went at
    whatever stood closest -- routinely the thing least worth reaching. Tier
    membership still asks about every foe, because you attack whoever ends up next to
    you; this only decides which way to walk when nothing is in range yet.

    `T.potential` is already cached per round, so this costs one division per foe.
    """
    best: int | None = None
    score = -1.0
    for f in foes(world, actor):
        health = world.get(f, Health)
        hp = max(1.0, float(health.hp)) if health is not None else 1.0
        ratio = T.potential(world, f) / hp
        if ratio > score:
            best, score = f, ratio
    return best


def _can_charge_from(world: Any, actor: int, dest: Any) -> bool:
    """Would a charge from `dest` reach anybody next turn?

    The same band `worth_standing`'s second tier uses: two squares out to the end of
    a charge. Split out so the approach rule and the scoring rule cannot drift apart
    on what "arrives" means.
    """
    from combat_engine.engine.grid import distance

    span = charge_reach(world, actor)
    if not span:
        return False
    for f in foes(world, actor):
        here = _square_of(world, f)
        if (here is not None and 2 <= distance(dest, here) + extra(
                world, actor, dest, f) <= span
                and not walled_off(world, actor, dest, f)):
            return True
    return False


def _likeliest(world: Any, actor: int, moves: list[Action]) -> list[Action]:
    """The same moves with the likeliest first, for a list about to be cut.

    Taken in turn from two orders: nearest to where it stands, and nearest to all
    its enemies together. The map's own order threw good squares away. #2060.

    A run to a square a walk also reaches goes last: it is never the better one.
    """
    from combat_engine.engine.grid import distance

    here = _square_of(world, actor)
    them = [at for f in foes(world, actor) if (at := _square_of(world, f)) is not None]
    walked = {a.dest for a in moves if a.kind != "run"}
    steps: dict[Any, int] = {}
    crowd: dict[Any, int] = {}
    for a in moves:
        to: Any = a.dest
        if to not in steps:
            steps[to] = distance(here, to) if here is not None else 0
            crowd[to] = sum(distance(to, at) for at in them)

    def order(first: dict[Any, int], then: dict[Any, int]) -> list[Action]:
        return sorted(moves, key=lambda a: (a.kind == "run" and a.dest in walked,
                                            first[a.dest], then[a.dest], str(a)))

    out: dict[int, Action] = {}
    for pair in zip(order(steps, crowd), order(crowd, steps), strict=True):
        out.update((id(a), a) for a in pair)
    return list(out.values())


def worth_standing(world: Any, actor: int, moves: list[Action]) -> list[Action]:
    """Camille's rule: only score destinations that could matter.

    **This is where a turn's cost is, not in the scoring.** `actions.legal` offers
    every reachable square -- measured, 210 of a creature's 226 options are a `move`
    or a `run` -- and scoring all of them was 15,155 evaluations for one fight. Most
    are squares no creature would ever want.

    So, Camille's rule, and it prunes for *quality* as much as for speed:

    * a creature that fights in melee wants to end up **adjacent to something**, and
      only if no square does that is approaching worth considering;
    * one that does not wants to be **out of reach but in range** -- not adjacent,
      because that hands over an opportunity attack, and not so far that it cannot
      shoot.

    Two things are deliberately kept beyond that rule. A hurt creature keeps its
    retreat, because `decide` has always backed away below a third of
    its hit points and pruning that away would silently remove the behaviour. And
    if the rule matches nothing, the closest approaches are kept, so a creature is
    never left with no way to move at all.

    Returns the destinations worth scoring. Ties break on `str` so a seed replays.
    """
    from combat_engine.engine.grid import distance

    near = foes(world, actor)
    if not near or len(moves) <= KEEP:
        return moves

    gates = gates_against(world, actor)
    far = {f: detours(world, actor, f, gates) for f in near}
    shut = any(d.shut for d in world.grid.doors)

    def steps(sq: Any, foe: int) -> int:
        """To walk, around walls. #2299."""
        return distance(sq, _square_of(world, foe) or sq) + far[foe].get(sq, 0)

    if mindless(world, actor):
        # Towards whoever is nearest. No square is better for what comes next,
        # none is safer, and being hurt is no reason to leave.
        def straight(a: Action) -> tuple[int, str]:
            to: Any = a.dest
            return min(steps(to, f) for f in near), str(a)

        return sorted(moves, key=straight)[:KEEP]
    melee = fights_in_melee(world, actor)
    reach = best_reach(world, actor)

    def gap(sq: Any) -> int:
        return min(steps(sq, f) + (
            FAR if (shut or sq in far[f]) and walled_off(world, actor, sq, f) else 0)
                   for f in near)

    # Which way to walk, as opposed to which squares qualify. See `aim`.
    target = aim(world, actor)
    goal = _square_of(world, target) if target is not None else None

    def toward(sq: Any) -> int:
        return steps(sq, target) if goal is not None else gap(sq)

    # Camille's two rules, as tiers. The first tier that has anything in it wins, so
    # a creature never considers a worse class of square while a better one exists.
    span = charge_reach(world, actor)
    danger = threatens_from(world, actor)
    mine = melee_reach(world, actor) or 1
    burst = close_reach(world, actor)
    first: list[Action] = []
    second: list[Action] = []
    third: list[Action] = []
    ranked: list[tuple[int, str, Action]] = []
    for a in moves:
        g = gap(a.dest)
        if melee:
            # **Anywhere its melee attack reaches**, not just adjacent. A reach-2
            # creature standing at two attacks something that reaches one without
            # being attacked back, and this kept `g <= 1` only -- so the square was
            # discarded before anything could score it. Measured: a reach-2 creature
            # ended adjacent on 92 of 109 attacking turns, having never been offered
            # the alternative. Both are kept now and the scoring chooses, which is
            # right because sometimes closing *is* better -- a flank needs adjacency.
            #
            # A square it could charge from is the next best, being one it can attack
            # from next turn.
            if g <= mine:
                first.append(a)
            elif span and 2 <= g <= span:
                second.append(a)
            elif g > danger:
                # **Camille's rule, and it applies to melee too.** If neither tier
                # matched anywhere then this creature cannot reach anything this turn
                # -- it is spending both actions walking -- so where it *stops*
                # matters, and stopping inside the enemy's reach means being hit
                # first for nothing. Just outside the band, closest first, so it
                # still makes as much progress as it safely can.
                #
                # Only reached when the better tiers are empty, which is what makes
                # "only when double moving" true: a creature that can attack or
                # charge from somewhere never considers these squares.
                third.append(a)
        else:
            # **Just outside what the enemy can reach, including its charge.**
            # Camille's rule for a creature that does not want to be in melee:
            # seven squares from something with speed six is inside its reach, and
            # the old test only knew about adjacency. Falling back to merely
            # out-of-melee-and-in-range is the second tier, for a board where
            # nowhere is safe.
            # A close burst or blast reaches from anywhere inside its own size, and
            # the band computed off the longest *ranged* row would have thrown those
            # squares away. Camille's point, and it is why `burst` is in here.
            if danger < g <= reach or (burst and 1 < g <= burst):
                first.append(a)
            elif 1 < g <= reach:
                second.append(a)
        ranked.append((toward(a.dest), str(a), a))
    if third:
        # Closest to the target it is walking at, not to whatever is nearest.
        third.sort(key=lambda a: (toward(a.dest), str(a)))
    # In one order whichever way the squares came, and the likeliest first where the cut
    # below will throw some away. #2127, #2060.
    keep = sorted(first or second, key=lambda a: (_STEPS.index(a.kind), a.dest, str(a)))
    if len(keep) > KEEP:
        keep = _likeliest(world, actor, keep)
    if edge_in_melee(world, actor):
        # Squares that flank come first for one who does more from there. #2502.
        keep.sort(key=lambda a: not any(_flanked_from(world, actor, a.dest, f) for f in near))
    keep = keep or third
    # A shift gives nobody a swing, and it came last here, so the cut took it first.
    shifts = [a for a in keep[KEEP:] if a.kind == "shift"]
    if not keep:
        # No tier matched, so close the distance instead. For a ranged creature with
        # nothing in range this is the same thing: get in range.
        ranked.sort(key=lambda t: (t[0], t[1]))
        keep = [a for _, _, a in ranked[:KEEP]]
    # Where getting there gives somebody a swing, the nearest squares that cost nothing
    # are weighed too: with the attack spent, standing beside a foe may not be worth one.
    kept = set(map(id, keep[:KEEP]))
    safe = []
    if any(provoked(world, actor, a) for a in keep[:KEEP]):
        ranked.sort(key=lambda t: (t[0], t[1]))
        free = (a for _, _, a in ranked
                if id(a) not in kept and not provoked(world, actor, a))
        safe = [a for a, _ in zip(free, range(SAFE), strict=False)]
    health = world.get(actor, Health)
    if health is not None and health.hp < health.max_hp * 0.35:
        # The retreats go in before the cut, or a full list throws them away.
        ranked.sort(key=lambda t: (-t[0], t[1]))
        away = [a for _, _, a in ranked[:3]]
        keep = [a for a in keep if a not in away][:KEEP] + away
    chosen = keep[:KEEP + 3]
    had = set(map(id, chosen))
    # The nearest squares to help a friend who is down from, where nobody gets a swing first.
    here, fight = _square_of(world, actor), world.encounter
    aid = [] if fight is None or not helps(world, fight, actor) else sorted(
        (a for a in moves if helped_from(world, fight, actor, a.dest)),
        key=lambda a: (len(provoked(world, actor, a)), a.kind == "run",
                       distance(here, a.dest), str(a)))[:SAFE]
    for a in (*shifts, *safe, *aid):
        if id(a) not in had:
            had.add(id(a))
            chosen.append(a)
    return chosen


@dataclass
class DoctrinePolicy:
    """The policy. One of them, as of this commit.

    **`LinearPolicy` is retired** -- Camille's call. It existed as a frozen baseline so
    that an A/B could attribute a regression, and that A/B turned out to be the wrong
    instrument: both sides of the board run the same policy, so an improvement helps
    the monsters as much as the party and largely cancels in the win rate. Measured
    twice on fresh seeds, the gap never survived Holm while the tactical counts moved
    hard. `scripts/scorecard.py` is the gate now, and it compares against committed
    numbers rather than against a rival.

    So the two classes are one, and **the two weight tables are one table of 52**.
    That is the thing I argued against when the second policy was created -- "forty-five
    interacting hand-set numbers cannot be moved one at a time, so a regression cannot
    be attributed" -- and the answer is that attribution now comes from the scorecard's
    per-side counts and `scripts/doctrine.py`'s per-term firing, which is finer-grained
    than an A/B ever was. Recording the reversal rather than making it quietly.
    """

    weights: dict[str, float] = field(
        default_factory=lambda: {**WEIGHTS, **DOCTRINE})
    #: Are the steps a power gives weighed? Not on a practice board: pricing them would
    #: price the powers that are being priced, and there it only has to come to blows.
    weighs_steps: bool = True
    memory: Memory | None = None
    #: Keeps a daily in hand until the fight is going badly.
    #: Retired with the `+6.0`-while-desperate bonus it gated. `reserved` asks whether
    #: the *fight* needs the daily, measured from both sides' capability, rather than
    #: whether this one creature is low on hit points -- which said nothing about a
    #: controller holding a daily while the fighter died. #314.
    desperate_at: float = 0.4

    def score(
        self, world: Any, encounter: Encounter, actor: int, action: Action
    ) -> float:
        return self.weigh(self.weighed(world, encounter, actor, action), action,
                          self.table(world, actor))

    def table(self, world: Any, actor: int) -> dict[str, float]:
        """The weights this creature is scored with. **Ask here, not `weights`.**"""
        return FIXED if mindless(world, actor) else self.weights

    def _made_to(self, world: Any, encounter: Encounter, actor: int, action: Action,
                 master: int) -> dict[str, float]:
        """The one action a dominated creature is made to take, as its dominator sees it:
        what it does to its own friends, and what it walks into. #2587."""
        # Who swings at it as it goes is asked with everybody on their own side.
        own = doctrine_features(world, encounter, actor, action)
        with counted_in(world, actor, master):
            f = self.weighed(world, encounter, actor, action)
        f = {k: v if k in COUNTS else 0.0 for k, v in f.items()}
        if f.get("hp_swing", 0.0) <= 0:
            f["is_power"] = f["is_charge"] = 0.0
        for k in TURNS_ROUND:
            f[k] = -own.get(k, 0.0) * (WALKS_IN if k == "into_hazard" else 1.0)
        return f

    def _leapt(
        self, world: Any, encounter: Encounter, actor: int, action: Action
    ) -> dict[str, float]:
        """A jump: a walk to each square it may come down in, by the chance of it. #2555."""
        f: dict[str, float] = {}
        for odds, short, giving in landings(world, actor, action):
            got = self.weighed(world, encounter, actor, short)
            got["threat_conceded"] = conceded(world, actor, giving) if giving else 0.0
            for k, v in got.items():
                f[k] = f.get(k, 0.0) + odds * v
        f["is_jump"] = 1.0
        return f

    def _climbed(
        self, world: Any, encounter: Encounter, actor: int, action: Action
    ) -> dict[str, float]:
        """A climb: a walk to the top or to the foot, by the chance of each. #2200."""
        f: dict[str, float] = {}
        for odds, ends in climbings(world, actor, action):
            got = self.weighed(world, encounter, actor, ends)
            if ends.dest == action.dest and "into_hazard" in got:
                # It holds on all the way down, so that is no fall.
                got["into_hazard"] -= (_falls(world, actor, ends.dest, ends.path)
                                       - _falls(world, actor, None, ends.path[:-1]))
            for k, v in got.items():
                f[k] = f.get(k, 0.0) + odds * v
        f["is_climb"] = 1.0
        return f

    def weighed(
        self, world: Any, encounter: Encounter, actor: int, action: Action
    ) -> dict[str, float]:
        """Every feature this action is actually scored on, after the lot of it.

        **Split out so an instrument cannot read a different dict from the one
        `weigh` is handed.** `scripts/doctrine.py` built its own copy by calling
        `doctrine_features`, which is only *part* of what this method assembles --
        the clauses below add `inert_costs_turn` and clear `allies_caught`,
        `is_power`, `closes_distance` and `is_total_defence` -- so every one of
        those was invisible to the only report that asks "is this weight
        load-bearing". It printed `never fired` for `inert_costs_turn` while the
        term was firing 1,115 times, and `never fired` is also what it prints for
        a weight nothing consults: the two cases were indistinguishable in the
        report built to tell them apart. #292.
        """
        T.keep_up(world)
        if (master := master_of(world, actor)) is not None:
            return self._made_to(world, encounter, actor, action, master)
        if action.kind == "jump":
            return self._leapt(world, encounter, actor, action)
        if action.kind == "climb":
            return self._climbed(world, encounter, actor, action)
        f = features(world, encounter, actor, action)
        if action.ref and benefits(action.ref):
            # **Help is not friendly fire.** A heal or a buff names allies on
            # purpose, so the feature is cleared before `weigh` rather than
            # compensated for after -- the number is never wrong in between.
            #
            # **The weight it was clearing no longer exists**, and this
            # comment used to state a figure for `allies_caught` as live.
            # `weights.get("allies_caught")` is `None` since `81e89b30`
            # retired it into `hp_swing`, so the clear is now belt and
            # braces: it keeps `scorecard`'s `allies_clipped` counter
            # honest for a healing row, which still reads the feature.
            # Kept for that, not for the weight. #1110.
            f["allies_caught"] = 0.0
            # **`allies_down_caught` is deliberately NOT cleared here**, and
            # a plant is why: clearing it changed nothing, because nothing
            # in `weigh` reads it. The exemption moved into
            # `_hits_a_downed_ally`, which asks whether the row *attacks* --
            # the ruling's own word is *risk hitting*, and a row with no
            # attack line cannot. That covers every heal and buff without
            # having to recognise one, which is just as well: `benefits`
            # reports False for `p16415`, a no-attack-line row naming a
            # single ally.
            #
            # **And `allies_down_caught` must never get a weight.** It is a
            # refusal, not a price: a `-inf` entry would make `0.0 * -inf` a
            # `nan` on every action catching nobody, and any finite
            # magnitude can be out-bid, which is what *never* rules out.
            # #328.
            # **And for the same reason, how hurt they are is the point.** #321 made
            # `target_damage_taken` and `targets_bloodied` count enemies only, since
            # a wounded *ally* in a blast was refunding most of the -7.0 above. But a
            # heal wants exactly that reading of exactly those creatures, and taking
            # it away cost one: a fixture caught the party dropping a two-charge heal
            # on a wounded ally in favour of an inert debuff. `features` carries the
            # ally halves separately and unweighted; this is where they are spent.
            f["target_damage_taken"] += f.get("allies_damage_taken", 0.0)
            f["targets_bloodied"] += f.get("allies_bloodied", 0.0)
        # `running` asked directly, **not** read off `f`: it is a doctrine term and `f`
        # is `policy.features`'s dict, so `f.get("already_on")` was always None and the
        # condition never fired. A predicate reading a field its source does not carry,
        # which is the failure the component file opens with -- and it looked exactly
        # like a working fix, because the scorecard printed identically.
        # **Also when the row's effect is already on everyone it names.** #314. The
        # gate asked only about the caster, so a debuff re-applied to the *same
        # enemy* was invisible: two agents on two different fights found a wizard
        # spending both its minors on the same enemy debuff back to back, where the
        # second cannot do anything. `inert_costs_turn` could not see it either --
        # it prices a move or a standard and 243 of 354 inert choices are minors,
        # which is right in general and leaves "the same minor twice" unpriced.
        mine_only = not action.targets or tuple(action.targets) == (actor,)
        on_already = bool(action.ref) and (
            running(world, actor, action.ref) if mine_only
            else all(running(world, t, action.ref) for t in action.targets)
        )
        # A blow hurts again, whatever the last one left on the target. A soldier whose
        # hit marks stood idle until its own mark ran out. #2612.
        on_already = on_already and not (not mine_only and any(
            T.expected_vs(world, actor, action.ref, t, arm=(action.weapon, action.branch)
                          if action.weapon or action.branch else None) > 0
            for t in action.targets))
        # **An attack row chosen with nobody to attack.** #314. `inert` answers
        # False for anything with an attack line, which is right for a row that
        # *has* a target and wrong for one that found none: a trample declaring an
        # attack and taking its targets from a walk was observed twice producing
        # zero attack rolls -- a standard action spent on empty floor -- while
        # collecting the full flat `is_power`. Checked here rather than in `inert`
        # because that caches on `(world, actor, ref)` and this depends on targets.
        # Nor does one do anything to a foe that lies there, to get up whatever it does. #2690.
        nobody = bool(action.ref) and _is_attack(action.ref) and all(
            T.spares(world, actor, action.ref, t) or _lies_there(world, t, action.ref)
            for t in action.targets)
        # `inert` looks at the target, and a stance changes the one who takes it.
        # One that shows no gain stays idle, so it can never outbid an attack.
        idle = bool(action.ref) and inert(world, actor, action.ref) and not called_in(
            world, actor, action) and not (
            not mindless(world, actor) and is_stance(world, actor, action.ref)
            and T.stance_gain(world, actor, action.ref) > 0)
        # Nor does it see an attack somebody else makes. With nobody who can, idle it is.
        idle = idle and not (action.ref and not mindless(world, actor)
                             and lent_blows(world, actor, action)
                             + lifted_blows(world, actor, action)
                             + guarded_inside(world, actor, action) > 0)
        if action.ref and (idle or on_already or nobody):
            # **An inert row is not a power, for scoring purposes.** `is_power` is a
            # flat +6.0, which made any row beat any alternative -- so a row that can
            # accomplish nothing was chosen 231 times in 1,127 decisions. Zeroed
            # rather than penalised: none of the ones measured cost a *standard*
            # action, so they were filling idle minor and free actions, and a free
            # action that does nothing costs nothing. What it must not do is outbid a
            # move that would have repositioned.
            #
            # **A row whose effect is already running counts as inert too**, for the
            # same reason: it accomplishes nothing *now*.
            f["is_power"] = 0.0
            if nobody:
                f["is_charge"] = 0.0
            # **And it has to lose to ending the turn, not tie it.** #796.
            # Zeroing `is_power` leaves an inert free or minor row scoring
            # whatever the generic terms happen to say, which was *exactly*
            # `is_end`'s own total in the case that issue measured. A tie is
            # all it takes: the row consumes nothing, so the pose recurs.
            #
            # **Scoped away from `benefits` rows, and that scoping is load
            # bearing.** `inert` asks three questions -- no attack line, no
            # damage on a scratch board, no effect laid -- and *restoring hit
            # points is none of the three*, so *every heal is classed inert*.
            # Measured over 18 fights: 261 party turns with somebody below
            # half hit points and 31 heals chosen, every one of them riding
            # on the `benefits` branch above handing it `allies_damage_taken`
            # to climb back over the alternatives. Penalising all inert rows
            # takes those 31 to **0** -- the party loses its heals in
            # exchange for fixing a tie.
            #
            # `benefits` is this component's own name for "this row is for an
            # ally, judge it on their condition", so it is the right question
            # and not a special case invented here.
            if not benefits(action.ref):
                f["inert_wastes_action"] = 1.0
            if action.cost in (ActionType.MOVE, ActionType.STANDARD):
                # **Moved back here from `doctrine_features` once #292 was fixed.** It
                # had been exiled there only so `scripts/doctrine.py` could see it
                # fire; now that the instrument reads `weighed`, a term can live
                # where its logic belongs instead of where the report can reach.
                # Verified by the move: `offered` is unchanged at 1,115.
                f["inert_costs_turn"] = 1.0
        if only_the_fallen(world, actor, action):
            # Camille, #328: *"Entities should generally not attack downed entities
            # directly."* The damage was already worth nothing; the flat was not.
            f["is_power"] = f["is_charge"] = f["is_coup_de_grace"] = 0.0
        if action.kind in ("move", "run") and action.dest is not None:
            # **Camille's rule: one move, then total defence -- not two moves.** A
            # second move is one the creature can only pay for with its *standard*,
            # and `closes_distance` pays 2.0 a square for it whether or not it
            # arrives anywhere, so a seven-square run collected +14 and hunkering
            # down could never compete. Measured: of the turns where a melee creature
            # could reach nothing at all, it ran on 37 of 69 at level 5 and 28 of 61
            # at level 10, and the remainder had already spent the standard on a
            # second move and could only end the turn.
            #
            # So a standard-funded move has to **arrive** to be worth the standard:
            # somewhere it can attack from, or charge from next turn. If it does not,
            # the squares travelled stop being worth anything and total defence wins
            # on its own small merit.
            #
            # The first move is untouched -- it still collects the full closing
            # figure, which is what keeps a creature approaching at all. This is the
            # distinction Camille drew between a double move and a single one, and it
            # is readable off the budget rather than guessed.
            budget = world.get(actor, Budget)
            second = budget is not None and budget.move <= 0
            if second and not mindless(world, actor) and not best_from(world, actor, action.dest) \
                    and not _can_charge_from(world, actor, action.dest):
                f["closes_distance"] = 0.0
            if second and not mindless(world, actor) and helped_from(
                    world, encounter, actor, _square_of(world, actor)):
                f["closes_distance"] = 0.0      # It has something better to pay for. #2627.
            if f.get("closes_distance", 0.0) > 0 and not mindless(world, actor):
                f["closes_distance"] *= gets_by(world, actor, action)
            gap, closer = f.get("nearest_enemy", 0.0), f.get("closes_distance", 0.0)
            if closer > 0 and any(
                    world.grid.apart(squares(world, actor), squares(world, who))
                    <= far + speed(world, actor)
                    for who, far, _, _ in helps(world, encounter, actor)):
                # A flat for each square would outbid a friend's life for a foe it won't
                # reach. So the walk is worth its share of the way to a round's blows.
                f["closes_distance"] = min(closer, closer / max(gap, 1.0) * T.potential(
                    world, actor) / self.weights["closes_distance"])
        if action.kind == "total_defence" and best_now(world, actor):
            # **Camille's rule: total defence is what you do when you have closed as
            # far as you can and still cannot reach anybody.** So it is worth nothing
            # while an attack is available from where the creature already stands --
            # `best_now` is exactly that question.
            #
            # Deliberately *not* gated on a charge being available: a charge scores in
            # the tens and wins on its own merits. Gating on `best_now` alone keeps
            # this one predicate rather than a second copy of the approach rules.
            f["is_total_defence"] = 0.0
        f.update(doctrine_features(world, encounter, actor, action))
        if own_second_wind(action.ref) and action.kind == "power" and (
                not world.need(actor, Powers).times("second-wind")
                and world.need(actor, Health).surges > 0):
            f["is_second_wind"], f["inert_wastes_action"] = 1.0, 0.0
        elif (action.kind == "second_wind" and action.cost is ActionType.STANDARD
                and cheaper_second_wind(world, encounter, actor)):
            # The same for a small action, and the main one is left for a blow. #2278.
            f["is_second_wind"] = 0.0
        if (f.get("inert_wastes_action") or f.get("inert_costs_turn")) and freed(
                world, actor, action) > 0:
            f["inert_wastes_action"] = f["inert_costs_turn"] = 0.0
        if f.get("stance_gain", 0.0) > 0 and f.get("inert_wastes_action"):
            f["inert_wastes_action"] = 0.0      # It guards, or strikes back.
            if later_blows(world, actor, action) > 0:
                f["inert_costs_turn"] = 0.0
        if _lets_it_act(world, encounter, actor, action):
            # Shut in it can do nothing at all. The flats for dropping something outweighed
            # a weak creature's attacks, and it never came out. #2543.
            f["is_drop"] = f["inert_wastes_action"] = 0.0
        if (action.ref and len(action.targets) == 1 and not f.get("hp_swing")
                and T.is_mark(action.ref) and not mindless(world, actor)
                and T.for_blows(world, actor, action.ref)):
            # A quarry, a curse, an oath: worth what it adds to the blows that follow, and
            # not a flat for being a power. One that adds nothing wastes the action. #2401.
            worth = T.mark_worth(world, actor, action.ref, action.targets[0],
                                 world.need(actor, Budget).standard > 0)
            f["is_power"], f["stance_gain"] = 0.0, worth
            f["inert_wastes_action"] = float(worth < WORTH_A_BOOST)
        to = _swaps_to(world, actor, action)
        near = foes(world, actor)
        if to is not None and near and f.get("reach_gained", 0.0) > 0:
            # A swap into a better square is a move, and paid like one. #2061.
            from combat_engine.engine.grid import distance

            f["inert_wastes_action"] = f["inert_costs_turn"] = f["allies_caught"] = 0.0
            f["closes_distance"] = f.get("nearest_enemy", 0.0) - min(
                distance(to, _square_of(world, e) or to) for e in near)
        if mindless(world, actor):
            # Last, so that nothing added above can slip past it. Flanking counts
            # for a blow struck now and never for a step.
            struck = action.dest is None
            f = {k: v for k, v in f.items() if k in NOW or k not in self.weights
                 or (k == "takes_flank" and struck)}
        return f

    def act(
        self, world: Any, encounter: Encounter, actor: int, options: list[Action]
    ) -> Action:
        """Prune the destinations, then take the best of what is left.

        `actions.legal` offers every reachable square and nine in ten options are one,
        so `worth_standing` filters before anything is scored. Sorting by `str` as well
        keeps two runs of a seed identical when several actions score the same.
        """
        T.keep_up(world)
        if (master := master_of(world, actor)) is not None:
            return self._bid(world, encounter, actor, options, master)
        moves = [a for a in options if a.kind in _STEPS and a.dest is not None]
        if len(moves) > KEEP:
            keep = set(map(id, worth_standing(world, actor, moves)))
            options = [a for a in options
                       if a.kind not in _STEPS or a.dest is None or id(a) in keep]
        usable = [aimed_at_the_best(self, world, encounter, actor, a)
                  for a in options if a.available] or options
        # Emptying a hand is worth something only as half of a swap, so it is not
        # weighed by itself: near enough to ending the turn, a training run that
        # tries second-best choices would throw its sword away. #1961.
        usable = [a for a in usable if a.kind not in HALVES] or usable
        # **A refusal is an option NOT OFFERED, not a score.** Camille's
        # ruling on `#328`: *"Party members using burst attacks should NEVER
        # risk hitting a downed PC."*
        #
        # Tried as `weigh` returning `-inf` first, and `api_smoke` refused
        # it within a minute -- **JSON has no infinity**, so the score
        # reached the wire as `null` and the client's own
        # `max(..., key=score)` died on `'>' not supported between NoneType
        # and float`. A large finite sentinel would cross, but
        # `policy/CLAUDE.md` is explicit that *a cost is the wrong shape
        # however large*, and a magnitude can be out-bid. Filtering is the
        # only form that cannot.
        #
        # **`or usable` is the fallback and it is load-bearing.** If every
        # option catches them, refusing the lot would leave `max()` an empty
        # sequence; the party keeps the full list instead and the ordinary
        # tie-break applies, which in practice is `end` at 0.001. Stated
        # rather than silent because it is the one case where *never* is not
        # absolute.
        spared = [a for a in usable
                  if not _hits_a_downed_ally(world, encounter, actor, a)]
        usable = spared or usable
        usable = [a for a in usable if not wasted_on_a_gate(world, actor, a)
                  and not hides_from_nobody(world, actor, a)] or usable
        # Its best blow may be at somebody it hasn't found: then it looks, if the blow is
        # still there after it, and else does the best of what is left. #2645.
        unfound = {id(a): got for a in usable if (got := at_the_unfound(world, actor, a))}
        if unfound:
            wish = max(nearest_only(world, actor, usable) if mindless(world, actor) else usable,
                       key=lambda a: (self.score(world, encounter, actor, a),
                                      a.kind == "end", str(a)))
            for look in options:
                if (look.kind == "spot" and look.available
                        and set(look.targets) & unfound.get(id(wish), set())
                        and self.leaves_the_blow(world, encounter, actor, look)):
                    return look
            # `aimed_at_the_best` may have turned a fair one to a hidden foe.
            plain = [a for a in options if a.available and a.kind not in HALVES
                     and not at_the_unfound(world, actor, a)]
            usable = [a for a in usable if id(a) not in unfound]
            told = {(a.kind, a.ref, a.dest) for a in usable}
            usable += [a for a in plain if a.kind == "power"
                       and (a.kind, a.ref, a.dest) not in told
                       and not _hits_a_downed_ally(world, encounter, actor, a)
                       and not wasted_on_a_gate(world, actor, a)]
            usable = usable or options
        if (prey := foes(world, actor)) and all(
                actor in hidden_from(world, e) and not revealed(world, e) for e in prey):
            # An action point is priced by the blow it would buy, and there is none.
            usable = [a for a in usable if a.kind != "action_point"] or usable
        if mindless(world, actor):
            usable = nearest_only(world, actor, usable)
        # **An exact tie goes to the option that advances the turn.** #796.
        # The tie-break used to be `str(a)` alone, and `"power..."` sorts
        # above `"end..."`, so a row worth exactly as much as ending the
        # turn won -- and if it is `action=FREE` it consumes nothing, the
        # identical pose recurs, and the identical choice is made. Measured
        # through the score-ranked client: 282 of 300 actions, round never
        # leaving 1.
        #
        # Camille approved this and the scoring half both. This is the half
        # that **cannot be re-broken by a new weight**, which is why it is
        # here as well as there: any future pair of tied options with one
        # of them free has the same shape, and a tie-break is the ranker's
        # business rather than the scorer's. 14% of decisions are tied at
        # the top, so this is not a rare branch.
        best = max(usable,
                   key=lambda a: (self.score(world, encounter, actor, a),
                                  a.kind == "end", str(a)))
        if unfound and best.kind == "end":
            # With no more than one action it can't look and strike too. Looking, or else
            # guarding, is better than standing there. #2645.
            for kind in ("spot", "total_defence"):
                for a in options:
                    if a.kind == kind and a.available:
                        return a
        if mindless(world, actor):
            return best
        return (self.step_first(world, encounter, actor, usable, best)
                or self.boost_first(world, encounter, actor, usable, best))

    def _bid(self, world: Any, encounter: Encounter, actor: int, options: list[Action],
             master: int) -> Action:
        """The best single action for whoever dominates this creature. #2587.

        There is no step or boost before it, as it gets one action. Every square is looked
        at: the ones worth walking it to are not the ones it would pick.
        """
        with counted_in(world, actor, master):
            usable = [aimed_at_the_best(self, world, encounter, actor, a)
                      for a in options if a.available and a.kind not in HALVES]
            usable = [a for a in usable
                      if not _hits_a_downed_ally(world, encounter, actor, a)
                      and not at_the_unfound(world, actor, a)] or options
        return max(usable, key=lambda a: (self.score(world, encounter, actor, a),
                                          a.kind == "end", str(a)))

    def step_first(self, world: Any, encounter: Encounter, actor: int,
                   usable: list[Action], blow: Action) -> Action | None:
        """The step into a flank that makes the blow better, if it pays. #2502.

        Like a boost, it is worth nothing after the blow, and the blow is still there once
        it is taken. Only for one that does more from a flank than land more often.
        """
        if (blow.cost is not ActionType.STANDARD or not blow.targets
                or not _is_attack(blow.ref) or world.need(actor, Budget).move <= 0
                or encounter.one_action(actor) or not edge_in_melee(world, actor)):
            return None
        near, now = foes(world, actor), best_from(world, actor, _square_of(world, actor))
        steps = []
        for a in usable:
            if (a.kind not in ("move", "shift") or a.dest is None
                    or not any(_flanked_from(world, actor, a.dest, foe) for foe in near)
                    or (more := best_from(world, actor, a.dest) - now) <= 0):
                continue
            # One who drops on the way strikes nobody.
            lost = 1.0 - still_up(world, actor, provoked(world, actor, a))
            steps.append((self.score(world, encounter, actor, a) - lost * (more + now),
                          str(a), a))
        if not steps:
            return None
        worth, _, step = max(steps, key=lambda one: one[:2])
        return step if worth >= WORTH_A_BOOST else None

    def boost_first(self, world: Any, encounter: Encounter, actor: int,
                    usable: list[Action], blow: Action) -> Action:
        """The power that makes this blow better, if there is one to use before it. #2288.

        A boost after the blow is worth nothing, and before it the blow always scores
        more. So it is asked here and not scored. One blow is not enough to say what a
        day's use is worth, so a daily only goes first if it would be used anyway.
        """
        if (not blow.ref or not blow.targets or blow.cost is not ActionType.STANDARD
                or T.row_damage(world, actor, blow.ref) <= 0):
            return blow
        found: list[tuple[float, str, Action]] = []
        for a in usable:
            p = get(a.ref) if a.ref else None
            if (p is None or a.kind != "power" or p.attack is not None
                    or (p.usage is Usage.DAILY and not (
                        later_blows(world, actor, a) > 0
                        and self.score(world, encounter, actor, a) > 0))
                    or a.cost not in (ActionType.MINOR, ActionType.FREE)
                    # Free and never used up, it would be chosen for ever.
                    or (a.cost is ActionType.FREE and p.usage is Usage.AT_WILL
                        and not (p.once_per_turn or p.once_per_round))
                    or not ((T.is_mark(a.ref) and set(a.targets) <= set(blow.targets))
                            or tuple(a.targets) in ((), (actor,)))
                    or is_stance(world, actor, a.ref)
                    or not self.leaves_the_blow(world, encounter, actor, a)):
                continue
            if T.is_mark(a.ref):
                gain = max((T.mark_gain(world, actor, a.ref, blow.ref, t)
                            for t in a.targets), default=0.0)
            elif is_shape(world, actor, a.ref):
                gain = shape_gain(world, actor, a.ref, blow)
            elif running(world, actor, a.ref):
                continue
            else:
                gain = T.boost_gain(world, actor, a.ref, blow.ref, tuple(blow.targets))
            if gain >= WORTH_A_BOOST:
                found.append((gain, str(a), a))
        if not found:
            return blow
        gain, _, boost = max(found, key=lambda one: one[:2])
        # There is one minor action, and somebody may need it more. The flat for being a
        # power is no need: a gain is counted in hit points and has none.
        flat = self.weights.get("is_power", 0.0)

        def bare(a: Action) -> float:
            return (self.score(world, encounter, actor, a)
                    - flat * self.weighed(world, encounter, actor, a).get("is_power", 0.0))

        # What goes on helping is worth more than this one blow gains. #1102.
        if later_blows(world, actor, boost) > 0:
            gain = max(gain, bare(boost))
        if boost.cost is ActionType.MINOR and any(
                bare(a) > gain for a in usable
                if a.cost is ActionType.MINOR and a.ref != boost.ref):
            return blow
        return boost

    def leaves_the_blow(self, world: Any, encounter: Encounter, actor: int,
                        boost: Action) -> bool:
        """Is the standard action still there after this boost? #2288.

        A minor is paid with the move once the minor is gone, and with the standard after
        that. A dazed creature has one action in all.
        """
        if boost.cost is ActionType.FREE:
            return True
        left = world.need(actor, Budget)
        return left.minor + left.move > 0 and not encounter.one_action(actor)

    def weigh(self, f: dict[str, float], action: Action,
              table: dict[str, float] | None = None) -> float:
        """The weighted sum, given features already computed.

        Split out from `score` so a subclass can adjust a feature *before* it is
        weighed without computing the dict twice -- `features` asks
        `Power.hit_chance` once per target, so it is not free. `DoctrinePolicy`
        is the caller: a healing row has to have `allies_caught` cleared before
        the -7.0 lands on it.
        """
        table = self.weights if table is None else table
        total = sum(table.get(k, 0.0) * v for k, v in f.items())
        if self.memory is not None and action.ref:
            total += self.memory.worth(action.ref, 5.0) * f.get("expected_hits", 0.0) * 0.4
        hurt = f.get("my_hp_fraction", 1.0)
        if f.get("is_second_wind") and hurt <= 0.5:
            # **Bloodied, and scaled by how far past it.** This was a cliff at 0.3
            # and a flat +12.0, and between them they meant the term was barely
            # exercised: a character below 30% is usually dead before its next turn
            # rather than lingering there, so the window came up on 2 of 88 turns.
            #
            # 0.5 because the printed rule lets you second-wind **at any time** and
            # bloodied is the natural line; scaled because 12.0 against a hit that
            # kills something is a losing trade at the line and an obvious one at
            # death's door, and a cliff cannot say the difference. 12 at bloodied,
            # 30 at zero.
            #
            # `<=`, not `<`: `Health.bloodied` is `hp <= max_hp // 2`, so a creature
            # on exactly half **is** bloodied. Checked rather than recalled, because a
            # boundary is the silently-wrong kind of thing this component produces.
            #
            # A/B'd across 48 fights an arm. Second winds taken **9 -> 49**, which is
            # the count this issue was filed on; the level-10 mean went 9.00 -> 8.62,
            # which is **inside** what #291 measured this instrument as able to
            # resolve, so it is reported and not claimed. #284.
            total += 12.0 * (1.0 + 1.5 * (0.5 - hurt) / 0.5)
        return total

    def trigger(
        self, world: Any, encounter: Encounter, actor: int,
        options: list[Any], prompt: str,
    ) -> Any:
        """Take a triggered row, or decline it. #313.

        **Nothing scored these at all.** `triggers._ask` offers `[ref, ""]` with
        taking it first -- deliberately, because with no policy installed a
        declared reaction that never fired would be the harder bug -- and
        `decide` had no `"trigger"` branch, so it fell through to `options[0]`
        and the answer was always yes. The whole triggered half of the game
        bypassed both weight tables, `allies_caught` included. Measured: a
        monster free-action close burst 5 that hits every other creature fired
        on round 1 against `targets=[5, 6]`, its own two allies and no enemies.

        **Declined only when it catches allies and no enemies at all**, which is
        deliberately narrower than "scores badly". The first attempt declined on
        `score < 0` and that was far too aggressive: a legitimate reaction scores
        unimpressively rather than positively -- `usage_encounter` alone is -0.5
        and `inert_costs_turn` is -6.0 for a row whose benefit the scorer cannot
        see -- so immediate interrupts went from **4 to 0** in one fight and six
        distinct triggered rows stopped firing. A reaction competes with nothing;
        the alternative is that nothing happens. So the bar is "is this actively
        self-harming", not "is this good".

        That bar cannot suppress a row which helps anybody, and that is what makes
        it safe to ship before the weights are sorted out. The mixed case -- a
        burst catching four enemies and one ally -- is left to `allies_caught`,
        and pricing that properly is #314.

        **Self is not an ally here**, matching `features`' own `t != actor` rule: a
        self-targeting interrupt aims at exactly one creature, the caster, and has
        to keep firing.

        Targets come from `dsl.candidates`, the same enumerator `actions.legal`
        uses, because a trigger's targets are not known until it runs and a
        self-centred burst's are geometric. No targets means nothing to decline
        on, which is right for a self-buff.
        """
        from combat_engine.engine.components import Side
        from combat_engine.engine.dsl import candidates, get

        ref = options[0] if options else ""
        if not isinstance(ref, str) or not ref:
            return options[0] if options else ""
        row = get(ref)
        if row is None:
            return ref
        # **Help is not friendly fire**, and leaving this out was a measured
        # regression rather than a theoretical one: a heal or a buff reaction
        # names allies and no enemies, which is exactly the shape declined below,
        # so the party's defensive reactions were switched off and `dropped to 0
        # hp` at level 10 went **58 -> 90**. `score` carries the same exemption
        # for `allies_caught` and this has to mirror it.
        if benefits(ref):
            return ref
        decline = next((o for o in options if o != ref), ref)
        try:
            aimed = tuple(candidates(world, actor, row))
        except Exception:
            return ref
        mine = world.get(actor, Side)
        if mine is None or not aimed:
            return ref
        friends = foes = 0
        for t in aimed:
            if t == actor:
                continue
            theirs = world.get(t, Side)
            if theirs is None:
                continue
            if theirs.team is mine.team:
                friends += 1
            else:
                foes += 1
        return decline if friends and not foes else ref

    def best_step(self, world: Any, actor: int, kind: str, options: list[Any]) -> Any:
        """The square of a step a power gives, by what the same step on the menu would
        score. It took the one nearest to an enemy. #2169.

        None where nothing weighs steps: no mind, no fight, or nobody to fight.
        """
        encounter = getattr(world, "encounter", None)
        near = foes(world, actor)
        if not self.weighs_steps or encounter is None or not near or mindless(world, actor):
            return None
        steps = [Action(kind=kind, cost=ActionType.FREE, dest=sq) for sq in options]
        # The nearest first: `max` keeps it where another is no better.
        steps.sort(key=lambda a: min(distance(a.dest, _square(world, f)) for f in near))
        kept = steps
        if len(steps) > KEEP:
            kept = [steps[0], *worth_standing(world, actor, steps)]
        return max(kept, key=lambda a: self.score(world, encounter, actor, a)).dest

    def decide(
        self, world: Any, actor: int, kind: str, options: list[Any], prompt: str
    ) -> Any:
        """Choices inside a power.

        A step inside a power keeps off a danger, and is then weighed like one on the
        menu (#2169). The badly hurt step away, and one with no mind goes toward the
        nearest enemy. The squares on the way there are not looked at. One of
        several enemies is the first who stands. Anything else takes the first option,
        which is sorted, so it is stable rather than arbitrary.
        """
        if (master := master_of(world, actor)) is not None:
            with counted_in(world, actor, master):
                return self.decide(world, actor, kind, options, prompt)
        if kind in ("push", "pull", "slide") and options and _is_square(options[0]):
            # Where to shove somebody. Into a danger, and a friend clear of one. #2158.
            # Then away from its friends, which is the
            # point of a push -- it is worth more than the square of damage
            # it came with. Ties break in sorted order, so a seed replays.
            mates = [
                a
                for a in _allies_of(world, actor)
                if alive(world, a)
            ]
            if mindless(world, actor):
                return options[0]
            shoved = _being_shoved(world, actor)
            burns = shove_burns(world, actor, *shoved) if shoved is not None else {}
            if burns:
                most = max(burns.get(sq, 0.0) for sq in options)
                options = [sq for sq in options if burns.get(sq, 0.0) >= most - 1e-9]
            if shoved is not None and shoved[0] not in enemies(world, actor):
                # A friend goes where it would step itself, not away from everybody.
                return self.decide(world, shoved[0], "shift", options, prompt)
            if not mates:
                return options[0]

            def isolation(sq: Any) -> tuple[int, Any]:
                return (min(distance(sq, _square(world, m)) for m in mates), sq)

            return max(options, key=isolation)

        if kind in ("shift", "move", "teleport") and options and _is_square(options[0]):
            health = world.get(actor, Health)
            retreat = (health is not None and health.hp < health.max_hp * 0.35
                       and not mindless(world, actor))
            # Off a danger it knows of where any square is, then as before. #2247.
            risk = {sq: _hazard_at(world, actor, sq) + _walk_burns(world, actor, sq)
                    + _falls(world, actor, sq)
                    for sq in options}
            options = [sq for sq in options if risk[sq] <= 0] or options
            if not mindless(world, actor):
                still = _still_struck(world, actor, options)
                options = [sq for sq in options if sq not in still] or options
            # The badly hurt step away: the score sees nothing in that. #2530.
            if not retreat and (
                    best := self.best_step(world, actor, kind, options)) is not None:
                return best
            foes = [e for e in enemies(world, actor) if alive(world, e)]
            if not foes:
                return options[0]

            def reach(sq: Any) -> int:
                return min(distance(sq, _square(world, e)) + extra(world, actor, sq, e)
                           for e in foes)

            # Not out of reach with a blow of the same power still to come. #2386.
            if retreat and T.still_to_swing(world, actor, prompt.rsplit(": ", 1)[0]):
                span = max(1, melee_reach(world, actor))
                options = [sq for sq in options if reach(sq) <= span] or options
            # Of two as near, the one out of a trap's reach. #2269.
            far = -1 if retreat else 1
            return min(options, key=lambda sq: (far * reach(sq), risk[sq]))
        if kind == "weapon":
            # Shot or thrown outside the menu: the one that does most. `max` keeps the
            # first of two as good, which is what the hero would have used. #2160.
            p = get(prompt)
            half = next((b for b in p.branches if p.reach_of(b).kind == "ranged"), 0
                        ) if p is not None else 0
            return max(options, key=lambda ref: T.row_damage(
                world, actor, prompt, (ref, half)))
        if kind == "choose":
            options = _the_standing(world, actor, options)
            if world.picking is not None and not mindless(world, actor):
                return _picked(world, actor, options, world.picking)
        return options[0]

    def react(
        self, world: Any, encounter: Encounter, actor: int, window: Event
    ) -> Action | None:
        """Take an opportunity attack whenever one is on offer, but not on the fallen.

        Deliberately blunt. Declining is occasionally right and a fitted
        policy can learn when; always taking it is the right default because
        the failure mode of the alternative -- silently never reacting -- is
        invisible in a log.
        """
        if not isinstance(window, OpportunityWindow):
            return None
        if not encounter.can_spend(actor, ActionType.OPPORTUNITY):
            return None
        if is_(world, actor, Condition.DAZED) or is_(world, actor, Condition.STUNNED):
            return None
        options = [
            a
            for a in _opportunity_options(world, encounter, actor, window.provoker)
            if a.available and not only_the_fallen(world, actor, a)
        ]
        if not options:
            return None
        return max(options, key=lambda a: (self.score(world, encounter, actor, a), str(a)))

    def explain(
        self, world: Any, encounter: Encounter, actor: int, action: Action
    ) -> dict[str, float]:
        """Every doctrine term and what it contributed. For an instrument.

        A weight nothing consults is this project's commonest bug, so the scorer is
        built able to say what it read.

        **Reads `weighed`, not `doctrine_features`.** It used to recompute the
        doctrine half on its own and so could not see a term `score` added
        afterwards. Still filtered to `DOCTRINE`, because that is what this method
        promises -- `policy.features`' own keys have their own report. #292.
        """
        d = self.weighed(world, encounter, actor, action)
        table = self.table(world, actor)
        return {k: table.get(k, 0.0) * v for k, v in d.items()
                if k in DOCTRINE}


def pool_shares(world: Any) -> dict[int, float]:
    """Every living creature's threat, for an instrument to print."""
    return {eid: T.threat(world, eid) for eid in creatures(world)
            if alive(world, eid)}
