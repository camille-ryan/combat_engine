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
3. 10 plays each way, on the same 10 sets of dice. The trial had 20.
4. **Short count**: stop where that creature's next turn ends, or when the fight does. The
   old AI's extra pay was for exactly that turn.

**The score**: hit points taken off the other team, less those lost by its own. 100 is an
ordinary creature of that level. A minion counts as 25. The range is worked out over
moments, not plays.

**Shown apart, never mixed in**: anybody dropped, encounter and daily powers spent, and
conditions laid, for each team. Then the score by level and by role.

| | |
|---|---|
| Heroes | 400 moments, spread evenly over levels 1, 5 and 10 |
| Monsters | 300, the same way |
| Seeds | 33,000,000 up, by 100. None are added afterwards |
| Where | the desktop, on the copy frozen after the next batch |

## First, 20 trial moments

20 hero and 20 monster moments, from seeds 34,000,000 up. They are not in the result.

* They say how much moments vary, so how small a gap the real run can show. That is written
  here before the rest is played.
* They are also played to the end of the fight. If the short count and the long one point
  opposite ways, Control hears before the rest is played.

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

## What the trial said, before the rest was played

On `b33eff11`, 40 moments, 1,600 plays, none broke.

| | short count | to the end of the fight | moments where both agree |
|---|---|---|---|
| heroes | +1.9, give or take 10.6 | -1.0, give or take 13.5 | 16 of 20 |
| monsters | -3.3, give or take 15.9 | -5.5, give or take 11.7 | 16 of 20 |

* The heroes' two averages have opposite signs. One moment at -117 does that to the long one.
* The worst-choice AI on 20 monster moments: -28, give or take 18. So it shows there too. 12
  of its 400 plays ran out of time and are left out, and one moment was lost with them.
* A moment's spread is 24 for heroes and 36 for monsters. The dice are only 10 to 12 of that.
  So more moments help more than more dice: 400 and 300 with 10 dice, not 200 and 100 with 20.

**A real gap the run sees 4 times in 5:** heroes about 4, monsters about 6. As a rough guess a
hero's turn is worth 18 and a monster's 13. So it sees about a quarter of a hero's turn, and
about half of a monster's. A smaller loss for monsters can be missed, and that will be said.

## The monsters again, 2026-12-25

Written before any of these were played.

The 700 moments were played with a fault in the game: a hero who failed a third death save
fought on (#2193). The heroes' result was clear. The monsters' was narrow, +4.1, give or
take 3.5, so theirs is played again.

* **300 monster moments**, 10 plays each way, on the same two AIs. The only change to the
  game is the fix for #2193. New seeds, from 50,000,000. None are added afterwards.
* It uses a kept copy of the old database, 719ae719, so that nothing else has moved.
* It runs on the desktop, after the new price days (#314).
* **The same words as before**: better or worse is outside the range, anything else is
  "can't tell".
* **Worse: the fix comes out for monsters**, or a better one is found first. Control hears
  at once. **Better or "can't tell": it stays**, and is reported as what it is.
