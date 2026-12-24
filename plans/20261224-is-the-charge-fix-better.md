# Is the AI better when a charge is paid once?

Written 2026-12-24, before any of it was played. #2084, branch `charge-once`.

## What the fix changes

At every choice in 24 fights (8 each at levels 1, 5 and 10, seeds 61,000,000 up, on
`1978bf6e`), the AI was asked twice: as it is, and with the fix. The fight went on with the
first answer.

| | turns | turns with another choice | |
|---|---|---|---|
| heroes | 577 | 46 | 8% |
| monsters | 293 | 8 | 3% |

Charges picked, now and with the fix:

| heroes | now | fixed | monsters | now | fixed |
|---|---|---|---|---|---|
| striker | 23 | 5 | skirmisher | 28 | 34 |
| leader | 26 | 12 | brute | 15 | 12 |
| defender | 27 | 22 | soldier | 11 | 11 |
| controller | 4 | 1 | controller | 4 | 2 |

Of 59 changed choices, 48 were a charge now. 26 of those become a move or a run, and 20 a power.
So it is mostly a fix for heroes. 24 fights is few, so these are rough.

## Can 600 days see it? No.

* **Expected gap, a guess:** 8% of hero turns change. If each gets a quarter better, that is
  2% of what heroes do, or about 2 surges' worth a day and about 1 day lost in 100. For
  monsters, less than half that.
* **What 600 days can show:** 5 to 6 surges' worth, 6 days lost in 100.
* Seeing 2 surges' worth would take about 4,000 days a run. That is too many for one fix.

## So: the same moment, played both ways

`scripts/moments.py` does it, for any two AIs. The old AI plays both sides of a fight. The
new one is asked at every choice too. Where they differ is a moment.

1. Pick at most one hero moment and one monster moment from a fight, by chance. So no two
   moments of a side share a fight.
2. Play on from there both ways. The new way, the side whose turn it was uses the new AI
   from that choice on. The other side uses the old AI both ways.
3. 20 plays each way, on the same 20 sets of dice.
4. **Short count**: stop where that creature's next turn ends, or when the fight does. The
   old AI's extra pay was for exactly that turn.

**The score**: hit points taken off the other team, less those lost by its own. 100 is an
ordinary creature of that level. A minion counts as 25. The range is worked out over
moments, not plays.

**Shown apart, never mixed in**: anybody dropped, encounter and daily powers spent, and
conditions laid, for each team. Then the score by level and by role.

| | |
|---|---|
| Heroes | 200 moments, spread evenly over levels 1, 5 and 10 |
| Monsters | 100, the same way |
| Seeds | 33,000,000 up, by 100. None are added afterwards |
| Where | the desktop, on the copy frozen after the next batch |

## First, 20 trial moments

20 hero and 20 monster moments, from seeds 34,000,000 up. They are not in the result.

* They say how much moments vary, so how small a gap 200 and 100 can show. That is written
  here before the rest is played.
* They are also played to the end of the fight. If the short count and the long one point
  opposite ways, Control hears before the 200 are played.

## What counts as better, written before the run

Heroes and monsters are judged apart, on the short count's score.

| | |
|---|---|
| Better | above 0 by more than its range |
| Worse | below 0 by more than its range |
| Can't tell | anything else |

* **Worse for either side: it does not go in**, and the changed choices are read one by one.
* **Anything else: it goes in.** Control's rule for this one: if it isn't worse it goes in,
  because charging when a plain attack is better is a fault by itself. "Can't tell" is still
  reported as "can't tell", with the smallest loss the run could have missed.
* The other lines decide nothing. If one is clearly worse, that is said beside the result.

**What it can't say:** whether days are won more often, or anything that pays off after the
short count ends.

## Is the tool telling the truth?

Tried on `1978bf6e`, seeds 61,000,000 up, before any trial moment was played.

* Asking the second AI does not change the fight: 2 of 2 fights the same as without it.
* Two commits with the same AI never differ: 0 of 250 choices.
* The same choice played twice on the same dice comes out the same, 3 of 3. New dice do not.
* An AI that picks its worst choice scores far worse: heroes -70, give or take 54, over 5
  moments. Monsters -40, give or take 42, over 6. 3 of its 48 plays ran past their time. In
  the one read, it could delay for ever. They are counted out loud.
