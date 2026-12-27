# Teaching the AI where the wizard should stand (#1883)

**Not run. `plans/20261225-which-mistakes-cost-most.md` takes its place.**

Written 2026-12-25, after the small test passed
(`plans/20261225-one-choice-on-the-side.md`). **Nothing is built or run until Camille says
yes.** Camille's yes so far covered the small test only.

## The question

The test showed that playing on tells which of two choices was better. Standing back was
clearly right in 12 of 68 moments and clearly wrong in 12. Can a simple model learn to say
which, from what is on the board, at moments it has never seen?

## What is learned

* **One choice:** at the start of a wizard's turn, play as today (A) or go to the safest
  square first (B). The same moments and the same two ways as in the test, with the same code.
* **Only the wizard is taught.** Monsters play as today, so mindless ones get no planning.
* **The model: ridge regression from scikit-learn**, one weight for each thing it is told. It
  guesses how many points B gains over A. It says B when the guess is above 0, else A.
* **What it is told, about 12 things, all read from the board before the turn:** how many
  foes can reach each of the two squares; how far away the safe one is; the wizard's hit
  points and surges; how many heroes and foes stand, and how hurt they are; how many foes
  the wizard could hit from each square; whether another hero stands between; the round;
  fights left; the level. The list is fixed before the first play.
* **Many moments, 4 plays of each way.** For the time it takes, 3 or 4 plays teach the most:
  with fewer, the time goes into getting to the moment, with more, into the same moment.

## Steps, and where it stops

| | what | desktop time |
|---|---|---|
| 0 | a trial of 30 moments: nothing breaks, the time is right. No scores read | minutes |
| 1 | 3,000 moments to learn from, about 900 days | 4.5 hours |
| 2 | 3,000 new moments to check it on | 4.5 hours |
| 3 | 2,400 whole days with it and the same 2,400 without | 6 hours |

**About 15 hours in all**, in three runs that can each be stopped and carried on. Each step
needs the one before it:

* **After step 1** the model is tried inside its own moments: taught on four fifths of the
  days, scored on the last fifth, five times over. If it gains nothing there, it stops. That
  costs 4.5 hours and not 15.
* **After step 2** the pass lines below decide. A fail stops it.

## Passed or failed

**Step 2, on moments it has not seen.** Both must hold:

1. **It picks better than today's AI:** the score of what it picks, less A, is above 0 by more
   than its margin (95%, worked out over days, since one day gives several moments).
2. **It also beats always standing back**, by its middle number. If always standing back does
   as well, nothing was learned about when, and a plain rule would do.

**Step 3, whole days:**

3. Nothing breaks, and the monsters' and heroes' turns take less than 10% longer.
4. **No harm:** the low end of the range of the day score is above -2 points.
5. It is called **better in whole days** only if the whole range is above 0.

The model is not changed after step 2 is read, and no moments or days are added.

**Passing does not put it in the game.** Camille sees the result first.

## What this size can see

Worked out from the 68 moments: their answers, each pulled towards 0 by its own noise, drawn
again and again, with a made-up sign on the board that goes with the answer more or less well.

* **Picking right every time would gain about 1.1 points a moment**, or 0.6 without the one
  moment that was worth 39.
* **Line 1, by how well the board gives the answer away** (0 not at all, 1 fully):

| | 0 | 0.2 | 0.4 | 0.6 |
|---|---|---|---|---|
| gain a moment, without the big one | 0.05 | 0.1 | 0.2 | 0.4 |
| line 1 holds, of 100 tries | 5 | 13 | 53 | 85 |
| gain a moment, with moments like the big one | 0.4 | 0.5 | 0.7 | 0.9 |
| line 1 holds, of 100 tries | 64 | 86 | 99 | 100 |

* **The 64 in the last row is why line 2 is there.** If big moments like that one are
  common, always standing back passes line 1 without anything learned.
* **Whole days will probably not show a gain.** A day has about 3 such moments, so 0.2 to 0.7 a
  moment is 1 to 2 points a day. 2,400 pairs of days give a margin of about 1.7, going by
  the 2,400 days of #2084. So line 5 is unlikely even if it works, and line 4 is the real one.

## The odds I give it

These are guesses. Nothing measured says how much the board gives away.

| | odds |
|---|---|
| goes on after step 1 | about 1 in 2 |
| passes step 2 | about 1 in 3 |
| passes step 3 with "no harm" | about 3 in 10 |
| a clear gain in whole days | about 1 in 10 |

**Why do it with those odds:** the wizard's place is one small choice. What is really tested is
whether an AI can learn a choice this way at all. If it can, the same tool does the choices
where more is at stake.

## What could fool it

* **The prices were measured on an older AI**, and a hero's price not by chance. Third fights
  use no price, so line 1 is also shown for them alone.
* **Two ways only.** The best square may be neither.
* **One big moment can carry an average.** Line 1 is also shown without the 10 biggest.
* **An earlier try at learning (#1883) made the AI worse.** It scored whole days and changed
  all weights at once. This one learns one choice, from plays that differ in that choice.

## Running it

* **On one fixed commit of master**, noted here before the first play, with the prices of #314.
* **Seeds of its own:** to learn from 70,000,000, to check from 72,000,000, whole days from
  74,000,000. None was used before, and 7001 to 7200 stay held back.
* Standard libraries only. No local model and no graphics card. One process on the Mac.
