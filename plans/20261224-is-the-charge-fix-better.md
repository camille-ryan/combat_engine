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

There is no set of saved situations in the repo yet, so this makes one.

1. Play fights with the AI as it is. Stop where the two answers differ. That moment is a
   situation. At most two from one fight, so no fight counts too much.
2. From there play on both ways: one takes the first answer, one the second. After that
   choice, each side of the pair uses its own rule for that creature's team. The other team
   uses the AI as it is.
3. Do it 20 times each way with new dice, the same 20 for both ways.
4. Stop at the end of the creature's next turn, or when the fight ends. Its next turn is
   counted because the old AI's extra pay was for exactly that turn.

**What decides:** hit points taken off the other team, less those lost by its own, as a share
of an ordinary creature's hit points at that level. Averaged over the 20, then over the
situations. The likely range is worked out over situations, not over plays.

**Also shown, deciding nothing:** creatures dropped on each team, by role, and by what the
charge became.

| | |
|---|---|
| Heroes | 200 situations, spread evenly over levels 1, 5 and 10 |
| Monsters | 100. They change less often, so they are dearer to find |
| Seeds | 33,000,000 up, by 100. None are added afterwards |
| Where | the desktop, on the copy frozen after the next batch |

**Can this see it?** Not known yet. The first 20 hero situations say how much they vary. They
are used only for that, are not in the result, and come from seeds 34,000,000 up. If a gap of
a quarter of a turn's work can't be seen with 200, that is said before the rest is played.

**What it can't say:** whether days are won more often, or anything that pays off later than
the next turn.

* Better than its range: the fix goes in.
* Worse than its range: it does not, and the changed choices are read one by one.
* Inside it: "too few to tell". Then it is Control's call, with the four wizard charges on
  #2084 as the reason to want it.
