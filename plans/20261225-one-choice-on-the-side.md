# Trying one choice on the side: a small test (#1883)

Written 2026-12-25, before anything was built or played. Camille was asked: *"may Policy run
a small test of the new way of learning? At one decision, it plays out two choices many
times and uses the new prices to see which leaves the party better off. It would start with
where the wizard stands."* The answer: *"yes"*. That covers the test. Nothing in how the AI
plays or scores changes until Camille has seen the result.

## The question

Can playing on from one moment, many times, tell which of two choices was better? If it
can, the AI can learn from its own choices one by one. If it can't, this way of learning is
not worth building.

## The moments

* **120 moments, 40 at each of levels 1, 5 and 10**, each from its own day. The days are
  the three-fight days the prices were measured on, seeds from 51,000,000, in order.
* **A moment is the start of a wizard's turn** where standing back is a real choice. Today's
  AI would end the turn on a square that some foe can reach and hit next turn. A square
  that fewer foes can reach is within its move, and it can attack somebody from there.
* **One a day**, drawn by chance from all the day has. A day with none is passed over, and
  the next seed is taken.

## Three ways to play each

| | the wizard's turn |
|---|---|
| **A, today** | what the AI does by itself |
| **B, stand back** | goes to the safest square first, stays there this turn, and the AI does the rest |
| **C, a mistake put in on purpose** | does nothing at all this turn |

The safest square is the one with the fewest foes able to reach and hit it next turn, plus
the free swings the walk there gives away. Equal ones: the shorter walk, then board order.

After that turn, today's AI plays both sides to the end of the fight, in all three ways.

## The score

* A lost fight is 0. After fight 3 it is the day score itself: 1, and half for each hero dead.
* After fight 1 or 2 it is what the price model of #314 expects of the day, from who is
  alive, their hit points, surges, dailies, item uses and action points.

**50 plays of each way**, on the same 50 sets of dice. So 18,000 plays.

## What tells a difference from luck

Moments are from different days, so each gives one number: the mean of B less A over its 50
plays. The range is 95%, worked out over the 120 moments. Outside it is "better" or
"worse". Anything else is "can't tell".

## Passed or failed

All three must hold:

1. **It sees the mistake put in on purpose.** C is worse than A by more than its margin. I
   guess 3 points, with a margin of about 1.5.
2. **It sees nothing where there is nothing.** A's first 25 plays against its last 25: no
   difference outside the margin.
3. **It can tell single choices apart, and not only the average.** Moments where B looks
   good in the first 25 plays also look good in the last 25. The two go together
   (correlation), and chance does as well in fewer than 5 of 100 shuffles. **Each group's own
   mean is taken off first**, a group being one level and one fight of the day, and the
   shuffles stay inside the groups. Otherwise the halves could agree only because standing
   back is good at level 1 and bad at level 5.

**Failed** is any of these not holding. If 1 or 2 fails, no other number is used. If only 3
fails, the average answer about the wizard stands, but learning choice by choice is out at
this size, and I say how many plays it would need.

**Where the wizard should stand is a result, not a pass line.** The test can pass with
"better", "worse" or "can't tell". Also shown, for each way: how often the wizard fell, how
often a fight was lost, and how many heroes died.

## What could fool it

* **The prices are only as good as they are.** A hero's price was not measured by chance. So
  the same table is shown for the third fights alone, where no price is used.
* **"Fewer foes can reach it" ignores shots.** A foe that shoots still can.
* **It is one step back, not a wizard who always stands back.** That would be the next
  question.

## Running it

* **What plays:** `cf8184fb`, on which the prices were measured, with the fix for #2212.
  Database 705eb5e0.
* **A trial first**, of 18 moments with 10 plays, on seeds from 38,000,000. It says how long
  a play takes, and **how far one play's score lies from the next within way A**. That
  compares no two ways, so it gives nothing away. No other score of it is read.
* **The number of moments and plays is then chosen from that spread**, and the sum is
  written here, with the smallest difference between moments it could see. After that the
  numbers stay. If even 4 hours can't see a difference I'd think likely, I say so first.
* **Checked on the Mac already**, on 6 moments from other seeds: the same dice give the same
  day twice, B ends the turn on its square, C does nothing, and a restart plays nothing twice.
  A few raw results of those 6, with 2 or 3 plays each, were seen while building. Their
  seeds, 38,900,000 and 38,900,100, are not used again.
* **Time:** I guess 2 to 3 hours on the desktop with 10 processes. The trial will say. If it
  comes out over 4 hours, I ask Control first and change nothing by myself.
* **It can carry on.** Each moment is one line in the file, written when its plays are done.
  A restart skips those. Stopping loses at most the 10 moments being played, about 15
  minutes.
* No moments or plays are added after the scores are seen. A moment that breaks is counted
  and shown, before any score.
* Standard libraries only: Python, numpy and scikit-learn. No local model. One process on
  the Mac, for building it.
