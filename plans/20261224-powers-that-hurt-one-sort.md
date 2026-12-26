# Powers that hurt one sort of creature

Written 2026-12-24, before any of it was played. #2089.

Some powers do more to one sort of creature, such as undead, or nothing to any other. The AI
priced them on a practice opponent of no sort. Now it prices them once for each sort it meets.

## How often it matters

60 dealt fights a level, seeds from 37,000,000. Fights where some price differs:

| level | heroes | monsters |
|---|---|---|
| 1 | 10 | 0 |
| 5 | 24 | 2 |
| 10 | 21 | 0 |

It changed 10 of 917 choices, all but a few the same swap of one power for another. Thinking
goes up 2%.

## The test

`scripts/moments.py`, `2237014e` (`think-faster`) as the AI that plays, `320186d6`
(`sorts-next`) as the one tried.

| | |
|---|---|
| Fights searched | 500 at each level |
| Heroes | up to 300 moments |
| Monsters | up to 100. Few are expected |
| Plays | 10 each way on the same dice, the short count |
| Seeds | 38,000,000 up, by 100. None are added afterwards |

**Expected gap:** heroes +3 to +8 a moment (100 is an ordinary creature's hit points). It is a
guess: the swap is a power that hits this sort for one that was priced above it by mistake.

**Can the run see it?** With spreads of 22 to 31, as in the last two runs:

| hero moments found | a real gap it sees 4 times in 5 |
|---|---|
| 300 | about 4 to 5 |
| 150 | about 5 to 7 |

So it sees the upper half of the guess and may miss the lower.

## What decides, written before the run

| heroes | then |
|---|---|
| better by more than the range, and monsters not worse by more than theirs | it goes in |
| can't tell | it stays out, and #2089 says so. Control may weigh the plain fault it mends |
| worse by more than the range | it stays out, and the moments it lost are looked at |

## Changed before anything was played, 26 December 2026

The single moments above were never played. Since then #2205 and #2211 went by whole days, with
"no harm" as the line for a plain fault in a sum. This is one too, so it is judged the same way.

* **400 days where it can matter**: a hero has a power whose price differs for some foe of that day.
  Picked by what is dealt, before anything is played: the first 400 from seed 56,000,000 up, in step
  over the levels. Of 210 days a level that is 84 at level 1, 155 at 5 and 161 at 10.
* Heroes with the fix (`sorts-again`, `678c69dc`) against heroes without (`halved-damage`, `5bae5dea`),
  the same days and the same monsters. Monsters are not tried: it changed almost none of their choices.
* **It goes in if** the day score is not down by more than its margin, nothing breaks, and a turn is less
  than 10% longer. If the score is up by more than 5 points, Camille is asked first.
* Expected: too small to see. Margin about 2.5 to 3.5 points.
