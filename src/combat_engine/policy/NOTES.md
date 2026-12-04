# AI Policy — notes

The measurements and worked cases behind the rules in `CLAUDE.md`.

**`CLAUDE.md` is the only authority.** This file is **not** a rules file:
it holds the evidence for rules stated there, and a sentence here that reads
like a rule is a *superseded* one. Several were corrected by `#1748` --
`cast.py`'s length, the content module count, the marker set, which seam
has how many sites -- so **never act on a figure or a statement from this
file.** Read it to understand why a rule exists; obey `CLAUDE.md`.

Derived from the file as it stood at `357f721e`, keeping the blocks that
did **not** survive into the rewritten rules. The full original is
`git show 357f721e:src/combat_engine/policy/CLAUDE.md`. Numbers are true as of the day each was measured
and are not maintained.

---


## Read fights with subagents before touching a weight

**The practice that has actually found improvements**, and Camille's call: for a
policy issue, spawn a handful of subagents, give each a fight log, and ask them to
name the poor tactical decisions. Then measure the ones that recur.

How to run it:

### Two things a log does not say, both of which have cost a day

**A condition that is re-applied every round looks exactly like a stuck one.** There
is no event when an effect refreshes a condition the creature already has, so the
reader sees one `ConditionApplied`, then silence, then `why='encounter over'` at
teardown. A creature dazed for seven straight rounds was filed as a duration bug on
that evidence; it was being re-dazed every round by a free-action burst, and the
`latch` logic was correct throughout. **Count the applications before believing the
duration** -- grep the attacker's hits on that target per round.

**Two different seeds used to be the same encounter.** `story.opposition` drew the
first four monsters by ref, so `--seed` varied the party, the terrain and the dice
and never the opposition. Three agents reading three "different" level-10 logs all
reported the same elite because it was in all three. Fixed -- the seed draws from
every usable monster now -- but the lesson survives: **check who is actually on the
board before generalising from a log**, and prefer several levels to several seeds.

### Three ways a statistic over a log lies, all three paid for in one sitting

A log is grep-able, which makes it easy to produce a confident number that is about
something else. Each of these produced a paradigm comparison that had to be withdrawn:

* **`PowerUsed` is not an attack.** A turn uses several non-attack rows -- stances,
  marks, features that fire on entry -- so counting uses read **138** where
  `AttackDeclared` read **94**. The first number said a party was idle in a fight
  where it was attacking nine times a round.
* **`Dropped` fires for both sides.** Unsplit, enemy deaths are counted as party
  casualties, which is the opposite verdict. **eids 1-4 are the party**; everything
  from 5 up is opposition, including summons and conjurations that take their own
  turns, so a one-enemy board legitimately shows eid 8.
* **A mean over three fights hides the only fight worth reading.** "6.7 party drops"
  for the solo shape was one fight with 18 and two with 0. Print per fight; let the
  outlier be visible rather than averaged into a property of the paradigm.
* **"eids 1-4 are the party, 5 and up are the opposition" is FALSE.** The wizard's
  familiar is party-side and is spawned *after* the monsters, so it lands at eid 6, 7,
  9, 10, 14 or 15 depending on how many there are. **Read `Side` off the component**;
  never infer a side from the number. Inferring turns friendly fire into legitimate
  attacks, a party-side death into a kill, and -- in a leader fight, where the familiar
  has few hit points and sits past nine monsters -- a familiar into a minion.

  This was given to four subagents as fact, twice. The second time, three of the four
  worked it out from the logs and corrected it themselves; the first time, two did and
  **it was not registered**, so the same wrong rule went out again. When an agent
  contradicts the brief, that is the most valuable line in its report.

  What it was hiding: party-on-party attacks were **20, not 11**, and damage landed on
  the party's own side was **176, not 74** -- most of it on the familiar, which the
  scorer had priced at nothing because its `output` is zero.

And the positive version: read the event's **definition** rather than inferring its
fields from one printed line. `Dropped`'s repr omits defaulted fields, which is what
made it look like an event about something other than hit points.

## Two ways a policy term is silently false

Both cost a day each, and neither showed up as a failure anywhere.

**A term can read a key its source does not carry.** `DoctrinePolicy.explain`
filters to `DOCTRINE`, and `policy.features`' keys are a different table — so
`explain()["allies_caught"]` is always absent. A counter built on it read **0 in
every state**, including with the −7.0 deterrent disarmed, and that zero was taken
as "this does not happen". It happens 93 times a run. Read `weighed()` when you
want everything; `explain()` only promises the doctrine half, and says so.

**A term built as a difference of baselines cannot express "avoid this".**
`reach_gained` is `best_from(dest) − best_from(here)`. Anything netted into
`best_from` lowers *both* ends, so lowering `here` inflates every move out of a bad
square rather than only the moves that fix it — it reads as "anywhere but here".
Netting friendly fire in that way made friendly fire **worse** (party blasts
clipping an ally 20 → 25) and was reverted. A penalty belongs where the choice is
made.

## The currency is small, and that is the usual reason a term does nothing

**This section described a weighting that no longer exists, and it was the
sentence a new term got sized against.** It said `threat_removed`,
`threat_conceded`, `reach_gained` *"and four others are shares of a side's
threat pool, weighted by `SHARE`"*, and that a blast catching three enemies
*"is worth about 1.3 after weighting"*, sized against `is_power` and a
negative constant on `allies_caught`. The figures are not repeated: a
number beside a dead name is what a later reader copies.

Three of those four claims are dead:

* **`SHARE` is read by no code.** It is assigned at `doctrine.py:311` and
  every other mention of it in the tree is a comment -- including two that
  record its retirement in the past tense.
* **`allies_caught` has no weight.** `81e89b30` retired it into `hp_swing`,
  so it is multiplied by zero.
* **`threat_removed` likewise**, by the same commit.

What is live: `hp_swing` at **1.0**, measuring hit points of advantage
directly, with nothing to convert and so nothing to fit. `is_power` is
still 6.0. The union of the two tables is **61** weights, not 51, of which
8 are declared zeros.

So the old sizing sentence would fit a new term to an October table.
`scripts/doctrine.py`'s per-term firing report is the live reference, and
`drivers.weights_named` now refuses any prose under `policy/` that puts a
number beside a weight the tables do not hold. (#314, #1110.)

So **a principled term in this currency routinely cannot carry a decision.**
Measured on a differential threat term built for #266 and then reverted: worth
**0.58** where the decision needed about **7**, and swapping it in for the flat
deterrent broke the acceptance test it was built to satisfy. Before building,
estimate the term's weighted size and compare it with what it has to outrank — and
expect that **converting one term at a time makes the AI worse**, because the two
currencies are an order of magnitude apart. That is #314's subject and it is a
whole-table recalibration, not a sequence of substitutions.

## Isolate a term before believing it

```
both terms on          blast -0.67   single +12.68   PASS
differential off       blast -0.09   single +12.68   PASS   <- the flat term did it
flat off               blast +20.33  single +12.68   FAIL
```

## What covers a policy change

**`api_smoke` is on that list because omitting it cost a revert.** This
file said a policy change cannot break a row, which is true, and a session
read it as "cannot break anything but rows" — ran `drivers`, `replay` and
the scorecard, and shipped a change that took `api_smoke` from 85/85 to
83/85. "Cannot break a row" is not "cannot break the wire".

What it catches is **the pinned day**, and the mechanism is worth knowing
before it looks like your bug: `play_day` pins level 3 seed 1 against a
recorded distribution where only **11 of 24** seeds clear all three legs,
and 14% of decisions are tied at the top. So **any** change that moves a
decision can flip that seed to a party wipe. Measured: three unrelated
changes — naming the search action, an `end`-wins-the-tie tie-break, and an
inert-row penalty — each did it **independently**. The first was reverted
before the other two showed the weight was not the cause.

So a red `api_smoke` after a policy change is usually the fixture and not
the change, and the question to ask is *which leg*. It is no longer a
failure: a wipe now **skips** the losing leg's snapshot comparison with a
named reason, because `Day._settle` buries the dead before the rest and
`rested` is empty by construction. #796, #1016.

* **Fixtures diverging is expected and is not the verdict.** Say which divergences
  are tie-breaks and which are repricings: 14% of decisions are already tied at the
  top, so a small term re-breaks ties and a few hundred events of difference is
  what one re-broken tie costs. Re-record in its own commit, never bundled.
* **Report the mixed result as mixed.** Attrition and rounds move in opposite
  directions often enough that picking the flattering pair is easy.
* **Time it against itself, not against a figure you remember.** A term calling
  `T.expected_vs` per target per decision *looked* like it had tripled the
  scorecard's runtime, and had not: 95s with against 104s without, which is inside
  the 15% run-to-run variance `audit._changed` already documents. The apparent
  slowdown was three `fight.py` runs contending for the same cores. Measure both
  arms back to back on an otherwise idle machine or do not claim a cost.

## Attrition is the metric, not win rate
