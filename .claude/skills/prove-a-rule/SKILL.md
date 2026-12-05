---
name: prove-a-rule
description: Write a drivers rule or an instrument check that is load-bearing — the claim from the card before the body, then an adversarial plant by an agent that did not write the assertion. Load before adding a drivers rule or a new check.
---

Load this before adding a `drivers` rule, an instrument check, or any
assertion about a printed rule.

**There are no unit tests here and none should be written.** The reason is
not taste: this engine's failure mode is *silently false* — a modifier
nothing consults, a gate on a context key that does not exist — and **a
unit test of the unit passes every one of those.** Only a real board shows
that nothing read it. A mock would assert the mock.

So the check is always: pose a board, run the real thing, assert what the
**card** says.

## The failure this skill exists to prevent

An assertion that looks correct and proves nothing. Counted across this
tree's own notes and docstrings:

```
"plant stayed green"                          43
"could not be posed" / unreachable            33
asserting the harness rather than the code    16
"weak assertion"                              10
"written from the passing case"                3
                                             105
```

Every one was found by somebody deliberately breaking the code and watching.
And the cause is recorded in one line, in `story/NOTES.md`:

> *"an assertion written from the passing case tends to cover the passing
> case. The plant is what says whether it was ever load-bearing."*

That is the whole problem: **an author who has just written the body knows
which call to look for, and asserts that** — the shape of the
implementation rather than the claim of the rule.

## 1. Write the claim from the card, before the body

**Order matters and it is free.** Read the printed rule — the spec, the
card's mechanical text — and write down what must be true, in one sentence,
*before* the implementation exists. A body that does not exist cannot bias
the assertion.

Write the assertion against **what the page promises**, not what the code
does:

| | |
|---|---|
| the card says a clamp is announced | assert the note names the figure |
| the card says one check per round | assert *which rounds*, so a round appearing twice is the claim |
| the card says the ally may swing | assert the ally's attack **resolved**, not that a verb was called |

**If you cannot state the claim without reading the body, that is the
finding** — the rule is about the implementation, and it will pass whatever
the implementation does.

## 2. Assert through the caller that runs in production

The commonest recorded form of a weak assertion is a probe that proves its
own setup:

* a driver that **spawned its own allies** and so proved its own spawn
  rather than the engine's;
* `Step.surprised` recording what `_fight` *intended* rather than what the
  board carried;
* a fixture **too small to defeat the rule it replaced**, so the old
  filter did the work and removing the new one changed nothing.

So: go through the real entry point, and **record what the board actually
did** — the board does not outlive the fight, which is why `Step.stood`,
`Step.surprised`, `Step.traps` and `Step.room` exist.

**An unobservable effect gets an event, never a harness that diffs state.**

## 3. Plant it — and have somebody else try to defeat it

**Break the thing the check watches and confirm it goes red.** A check that
has never failed has never been shown to work. Break it the way a real
author would, not the way you built it.

**A plant that fails to go red is a finding either way.** Do not adjust the
plant until you know which of the two is wrong — the check or the thing.

### The adversarial half, which is new and is the point

The weakness in planting is that **the same session writes the assertion
and the break that validates it**, so both can be weak together. Recorded
instances: *"a plant placed where it could not stick"*, *"a plant that
crashes proves less than one that reddens an assertion"*, *"one plant was
simply wrong"*.

So for a rule that matters, delegate the plant to an agent that **did not
write the assertion**, and give it the opposite objective:

> You have the implementation and this assertion. **Find a change to the
> implementation that breaks the printed rule and that this assertion will
> NOT catch.** Report the change and whether the assertion reddened.

* **It finds one** → the assertion was weak. Strengthen the assertion, not
  the plant.
* **It cannot** → that is the evidence the assertion is load-bearing, and
  it is much stronger than one hand-picked break reddening.

Give the agent the body and the assertion. It does **not** need the card —
its job is adversarial, not interpretive.

### Plants that prove nothing, so do not count them

* **a crash is red and says nothing about which rule broke.** Guard the
  driver's own reads; eleven plants on one rule first reddened by crashing.
* **a runaway plant.** One fired an arrival hook every *turn* and the run
  had to be killed. Snapshot the good state first and restore from the
  snapshot — never `git checkout`, which discards uncommitted work.
* **a plant on a dead line.** If removing a line changes nothing, you have
  found dead code, not a working check.
* **an expired hold, or a guard the board already satisfies**, makes a
  plant pass for the wrong reason.

## 4. Clear `__pycache__` between a break and its restore

A restore landing in the same second as the `.pyc` does not invalidate it,
so the tree reads correct and runs broken.

```
find . -name __pycache__ -type d -exec rm -rf {} +
```

A killed plant run also leaves the tree broken in a way `grep` will not
find — write an `IN_FLIGHT` sentinel naming the applied plant, and check
whether the driver still passes rather than whether a signature is absent.

## 5. Say what the plant showed, in the commit

Not "added a driver rule". The number that means something is **how many
plants reddened on the first attempt**, and how many assertions existed only
because one did not:

> *21 plants, 19 red. Five assertions exist only because a plant stayed
> green.*

That sentence is the evidence. Without it the rule is a claim about a claim.

## What this does not fix

**Drift.** A rule correct when written goes stale when a later commit
correctly changes the behaviour — measured at **17 rules, 35 arms** red
after 18 commits of narrow gating, *"and every one was a correct later
commit invalidating an older rule's assertion."* That is a cadence problem,
not a weakness problem: run `drivers.py --tries 40` once per batch. Load
`gate-a-change` for the cadence.
