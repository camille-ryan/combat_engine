# The AI counts what an attack sets off (#2033, #1941, #2085)

Written 2026-12-26, before any day was played. Built on `fuller-again`, on top of the fix for powers
that hurt one sort of creature (#2089).

The AI's price for an attack left out three things: extra damage a feature adds, such as a rogue's
against an enemy it has the edge on; what answers an attack being made; and a second roll.

## How it is judged

* **Ordinary days**, 200 at each of levels 1, 5 and 10, seeds from 57,000,000. Each is played three
  ways: old against old, heroes new, monsters new. 1,800 days.
* New is `fuller-again`. Old is `sorts-again`, so #2089 is on both sides.
* **It goes in if**, for heroes and for monsters, the side with it does not do worse by more than its
  margin, nothing breaks, and a turn is less than 10% longer. It is a fault in a sum, so no gain is
  needed.
* If the heroes' day score is up or down by more than 5 points either way, Camille is asked first.
* Margin: about 3 points a side.

## What I expect

Heroes a little better, by 1 to 3 points, mostly from the rogue. That is a guess. Below 3 the days can't
show it.

**Time to think is the risk.** Counted on 12 fights it does about 13% more work a turn, and about 3% more
a fight, which is shorter. If a turn is over 10% longer on the days, it is trimmed and timed again.
Only the time: the score is not played again.

## Changed the same morning, before any day was played

A fourth thing the price left out goes in the same days: a bonus added after a near miss (#2101,
branch `near-misses`). It is the same kind of fault, in the same sum, and it saves 95 minutes of play.

* New is now `near-misses`. Old, the days, the seeds and the marks stay as above.
* One result decides all four. If it fails, they are played apart to see which one it was.
* On the page check's test day the party now loses the third fight, so one of its 225 checks was skipped.
  That is one day of dice. These 600 are what tells.
