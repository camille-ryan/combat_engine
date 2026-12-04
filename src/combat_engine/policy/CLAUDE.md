# AI Policy

What the AI *chooses*, never what the rules allow. A row is legal or it is
not — that is `engine/`. This component decides which legal thing a creature
does, and **it may be wrong without anything being broken.**

Global rules are in the root `CLAUDE.md`. This file is what is different
here.

## Read fights with subagents before touching a weight

Camille's call, and the practice that has actually found improvements: spawn
a handful of subagents, give each a fight log, ask them to name the poor
tactical decisions, then measure the ones that recur.

It beats reading the code because a weight is a number in a table and a
mistake is a creature standing in the wrong square on round 4. The table
does not show you that, and the scorecard's aggregates do not either.

```
uv run scripts/fight.py --seed 7 --level 10 > /tmp/log7.txt
```

* **Three to five agents, one log each**, different seeds *and levels*.
  Independent readings; do not give one agent five logs.
* **Ask for specific criticism** — round, creature, what it did, what it
  should have done, why. "The AI plays badly" is not actionable.
* **Treat the output as hypotheses, not findings.** An agent cannot see the
  scores, so it will confidently explain decisions it has guessed at. What
  it is good at is noticing that something looks wrong.
* **A criticism two agents raise independently is worth measuring.** One
  agent's is worth reading and nothing more.
* **When an agent contradicts the brief, that is the most valuable line in
  its report.** A wrong rule was handed to subagents twice because the first
  round's corrections were not registered.

## Reading a log

* **Read `Side` off the component; never infer a side from an eid.** The
  wizard's familiar is party-side and spawns *after* the monsters, so it
  lands at whatever eid is free. Inferring turns friendly fire into
  legitimate attacks and a party-side death into a kill.
* **Count the applications before believing a duration.** Nothing is emitted
  when an effect refreshes a condition the creature already has, so a
  re-applied condition is indistinguishable from a stuck one in the log.
* **Check who is actually on the board before generalising**, and prefer
  several levels to several seeds.
* **`PowerUsed` is not an attack.** A turn uses several non-attack rows, so
  counting uses reads far above `AttackDeclared`.
* **`Dropped` fires for both sides.** Unsplit, enemy deaths count as party
  casualties — the opposite verdict.
* **Print per fight; never a mean over a handful.** One fight with a wipe and
  two clean ones averages into a property of the paradigm that no fight had.
* **Read the event's definition, not one printed line.** A repr omits
  defaulted fields, which is enough to make an event look like it is about
  something else.

## Two ways a policy term is silently false

* **A term can read a key its source does not carry.** `explain()` only
  promises the doctrine half and says so; `policy.features`' keys are a
  different table, so a counter built on `explain()` for one of those reads
  **0 in every state** — including with the term it is watching disarmed,
  which reads as "this never happens". **Read `weighed()` when you want
  everything.**
* **A term built as a difference of baselines cannot express "avoid
  this".** Anything netted into both ends lowers both, so it reads as
  "anywhere but here" rather than as a penalty on the thing you meant.
  **A penalty belongs where the choice is made.** Netting friendly fire that
  way made friendly fire measurably *worse* and was reverted.

## Sizing a term

* **Never put a number beside a weight name in prose here.**
  `drivers.weights_named` refuses any comment, docstring or markdown under
  `policy/` that does — it exists because a stale sizing sentence in this
  file was what a new term got fitted against, and two of the three names in
  it were multiplied by zero by then. **`scripts/doctrine.py`'s per-term
  firing report is the live reference.**
* **Estimate the term's weighted size and compare it with what it has to
  outrank, before building it.** A principled term in this currency
  routinely cannot carry a decision — one was worth under a point where the
  decision needed about seven.
* **Expect that converting one term at a time makes the AI worse.** The
  currencies are an order of magnitude apart, so this is a whole-table
  recalibration and not a sequence of substitutions. #314.

## Isolate a term before believing it

Zero the weight and run the same probe. **If the verdict does not change,
the term is not what produced it** — a term that passes a test the old
behaviour also passes has been shown nothing.

## What covers a policy change

**`audit.py` covers nothing here**, deliberately: a policy decides among
options the rules already allow, so no row changes. `NARROW`'s docstring
records that reasoning.

```
uv run scripts/scorecard.py        the numbers. --save is its own commit
uv run scripts/replay.py verify    fixtures WILL diverge; see below
uv run scripts/fight.py            one readable fight
uv run scripts/api_smoke.py        the day — and it is the one that catches this
```

* **`api_smoke` is not optional.** "Cannot break a row" is not "cannot break
  the wire": a session that ran `drivers`, `replay` and the scorecard and
  skipped this shipped a change that had to be reverted.
* **A red `api_smoke` after a policy change is usually the pinned day, not
  your change** — ask *which leg*. `play_day` pins one seed against a
  recorded distribution where most seeds do not clear all three legs and a
  seventh of decisions are tied at the top, so **any** change that moves a
  decision can flip it. Three unrelated changes each did it independently.
  #796, #1016.
* **Fixtures diverging is expected and is not the verdict.** Say which
  divergences are tie-breaks and which are repricings. Re-record in its own
  commit, never bundled.
* **Report a mixed result as mixed.** Attrition and rounds move in opposite
  directions often enough that picking the flattering pair is easy.
* **Time it against itself, not against a figure you remember.** Measure
  both arms back to back on an otherwise idle machine, or do not claim a
  cost — run-to-run variance here is wide enough to swamp a real change, and
  concurrent `fight.py` runs contending for cores have been mistaken for a
  threefold slowdown.

## Attrition is the metric, not win rate

Camille's call on #267: a party beating a standard encounter from full
resources is the **intended** outcome, so a win rate measures the wrong
thing. What a fight costs is **surges, dailies and action points**, and a day
is four fights. The scorecard prints those, plus "dropped to 0 hp" and "with
their second wind still unspent" — the second is half of every drop and the
clearest signal in the file.

**Round counts have a stated target band (#217) and the scorecard's "lower
is better" default disagrees with it**, so the two instruments can call one
change good and bad. #217 is the one with a target.

---

**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
