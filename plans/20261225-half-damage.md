# The AI counts half on a creature that takes half (#2211)

Built on `halved-damage` (`4b95a0f7`). Not measured in whole days. It waits for the price
days (#314), the charge moments (#2084) and #2205.

## How much it changes

Counted in the first 4 rounds of 6 fights that have such a creature (4 at level 1, 2 at level 5):
heroes chose differently 13 of 286 times, 12 of them another target. Monsters 1 of 88.

**A correction, before any day was played.** This said that few fights have such a creature,
from 6 fights found. That count stopped at four a level, so it could not say how common they
are. Dealt as whole days, 132 a level from seed 54,000,000 up, days with at least one:

| level 1 | level 5 | level 10 |
|---|---|---|
| 76 | 31 | 12 |

So it matters most at level 1. Most days at 5 and 10 still have none.

## How it is judged

* **Only days with such a creature are played**: 400 days, heroes new against heroes old,
  the same days. They are picked by what is dealt, before anything is played. The first 400
  from seed 54,000,000 up, in step over the three levels, so most are at level 1.
* The line, written before: the day score is not down by more than its margin, nothing
  breaks, and a turn is less than 10% longer. No gain is needed: it is a fault in a sum.
* What I expect: too small to see. Heroes should hit such a creature a little later, and
  the ones that take all of a blow a little sooner.

## What came out, 26 December 2026

**No harm to see. It goes in.** 400 days, 800 played, none broke, every pair with the same start.

| | new | old | difference |
|---|---|---|---|
| day score, all levels | 65.1 | 65.2 | -0.1 ± 2.5 |
| level 1, 258 days | 73.5 | 73.7 | -0.2 ± 2.0 |
| level 5, 106 days | 50.2 | 49.8 | +0.5 ± 7.5 |
| level 10, 36 days | 47.9 | 49.3 | -1.4 ± 10.9 |

A day takes 25 seconds both ways. Harm smaller than about 2.5 points can't be ruled out. The monsters
were not tried with it.
