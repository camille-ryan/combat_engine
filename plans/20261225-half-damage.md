# The AI counts half on a creature that takes half (#2211)

Built on `halved-damage` (`4b95a0f7`). Not measured in whole days. It waits for the price
days (#314), the charge moments (#2084) and #2205.

## How much it changes

Counted in the first 4 rounds of 6 fights that have such a creature (4 at level 1, 2 at level 5):
heroes chose differently 13 of 286 times, 12 of them another target. Monsters 1 of 88.

**Few fights have one.** It took 107 fights at levels 1 and 5 to find those 6, and 80 at
level 10 held none. So in days dealt at random nearly every day would be the same twice, and
"no harm" would say nothing.

## How it is judged

* **Only days with such a creature are played**: 400 days, heroes new against heroes old,
  the same days. They are picked by what is dealt, before anything is played.
* The line, written before: the day score is not down by more than its margin, nothing
  breaks, and a turn is less than 10% longer. No gain is needed: it is a fault in a sum.
* What I expect: too small to see. Heroes should hit such a creature a little later, and
  the ones that take all of a blow a little sooner.
