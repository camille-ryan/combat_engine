# The AI and a gate (#2221)

Written before anything is built or measured. It goes beside #2205, since both are about
whom to aim at, but it is built on its own branch and measured on its own.

**What was seen.** Once, by hand, in `keep` `encounter-5-17-hold-the-gate`: a hero played by
the computer spent `x0_141` on a spot where the only thing it hit was the party's own gate.

Three scenes have a gate. In `keep` it holds the foes back. In `thunderspire`
(`encounter-h1-the-portcullis`) and `slaying-stone` (`encounter-5-vermin-infestation`) it
holds the party back. It stands on the side of whoever it keeps safe.

## What should change

1. **Your own gate is nothing to aim at.** An attack that hits only that is worth nothing. One
   that also hits a foe counts the damage to the gate as a loss, never as a gain.
2. **A gate is no foe.** Nobody walks to it, keeps away from it or spends a big attack on it
   just because it is there.
3. **A gate in the way is worth breaking for the way it opens.** Only for the side it holds
   back, and only while it keeps them from somebody they want to reach. Somebody who can
   shoot through the bars weighs that against it. This is the hard part: without it, 2 could
   leave both sides standing about.

A wall that a power raises is the same kind of thing on the board, so it gets the same.
Whether that is right for each of them is checked before building.

## First, how big is it?

20 fights in each of the three scenes, on the live code. Count:

* attacks where a side's own gate is the only thing hit, and what was spent on them;
* attacks on the gate by the side it holds back, and the round in which it breaks;
* turns where a creature does nothing, and fights that reach the round limit.

If nearly all of it is point 1, only point 1 is built.

## How it is judged

The same 20 fights in each scene, before and after, the same seeds:

* attacks on only one's own gate: **none**;
* the gate that holds a side back still gets broken, no more than a round later on average;
* no more fights at the round limit, and no more idle turns;
* fights in rooms with no gate and no wall play **exactly** as before. That is checked on the
  recorded fights, so whole days are not needed for it.

Wins are shown, but 20 fights can't judge them.

## What the count said

20 fights in each scene on `f5a38e10`, five heroes, level 4, 4 and 1.

| | keep | thunderspire | slaying-stone |
|---|---|---|---|
| attacks that hit only one's own gate | 2 of 1,043 | 0 | 0 |
| attacks that hit one's own gate and a foe | 3 | 0 | 0 |
| the held side's attacks on the gate | 80 | 80 | 130 |
| of those, daily attacks on the gate alone | 0 | 2 | 8 |
| the gate breaks in round | 1 to 4, all 20 | 1, in 14 | 1 or 2, all 20 |

* **What was seen by hand is rare**: twice in 20 fights, once with a daily attack.
* **The side a gate holds back already breaks it**, and soon. In thunderspire the heroes win
  six fights without it, by shooting through. So point 3 needs nothing built.
* **Not looked for, and bigger:** heroes spend daily attacks on a gate, 10 in 40 fights. The
  gate falls in the first round anyway, and a daily doesn't come back until the next day.

**So this is built, and no more:**

1. Nobody is offered an attack that hits only what stands on their own side to keep a way shut.
2. Nobody spends a daily attack on a gate or a wall alone, if they can do anything else.

An own gate beside a foe is left as it is: the harm to it is already counted as harm to a
friend. The lines under "How it is judged" stay, and one is added: **no daily attacks on a
gate alone**.

## Before and after

The same 20 fights in each scene, `97c990eb` against `19d9f131`:

* attacks on only one's own gate: 2 to 0. Daily attacks on a gate alone: 10 to 0;
* the gate breaks in 54 of 60 fights both times, at most 0.05 of a round later on average;
* idle turns 76 to 69, wins 13, 20 and 18 both times, longest fight 13 rounds both times;
* 50 of the 60 fights, and the eight recorded ones, are exactly the same.

**Passed.** It sits on #2205 and goes in with it or after it.
