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
