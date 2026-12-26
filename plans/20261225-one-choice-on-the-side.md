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

* **72 moments, each from its own day: 8 from each of the three fights of the day, at each
  of levels 1, 5 and 10.** So 24 from first fights, 24 from second and 24 from third. The
  days are the three-fight days the prices were measured on, seeds from 51,000,000, in
  order, 48 days a level. If a fight has fewer than 8, it has fewer. No days are added.
* **A moment is the start of a wizard's turn** where standing back is a real choice. Today's
  AI would end the turn on a square that some foe can reach and hit next turn. A square
  that fewer foes can reach is within its move, and it can attack somebody from there.
* **One a day**, drawn by chance from one fight of it: the first fight in one day, the second
  in the next, then the third. A day with none there is passed over.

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

**140 plays each of A and B, and 40 of C**, on the same dice. So 23,040 plays.

## What tells a difference from luck

Moments are from different days, so each gives one number: the mean of B less A over its 140
plays. The range is 95%, worked out over the 72 moments. Outside it is "better" or
"worse". Anything else is "can't tell".

## Passed or failed

All three must hold:

1. **It sees the mistake put in on purpose.** C is worse than A by more than its margin. I
   guess 2 to 3 points, with a margin of about 1.
2. **It sees nothing where there is nothing.** One half of A's plays against the other half:
   no difference outside the margin.
3. **It can tell single choices apart, and not only the average.** Moments where B looks
   good in one half of the plays also look good in the other. The two halves go together
   (correlation), and chance does as well in fewer than 5 of 100 shuffles.
   * **Each group's own mean is taken off first**, a group being one level and one fight of
     the day, and the shuffles stay inside the groups. Otherwise the halves could agree
     only because standing back is good at level 1 and bad at level 5.
   * **Each moment is counted in its own spread**, how far one play lies from the next. A
     moment where that is under 1 point is left out: nothing is left to decide there.
     Without this, days made up with nothing in them passed 10 times in 100, not 5.

**Failed** is any of these not holding. If 1 or 2 fails, no other number is used.

**If only 3 fails, that means "too small to see at this size", and not "doesn't work".** The
odds that it holds are about even, and that was said before the run. The average answer
about the wizard stands, nothing is learned choice by choice from this run, and I say how
many plays it would need.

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
* **The trial's answer, 2026-12-25:** 540 plays, none broke. One play's score lies about 2
  points from the next in a first fight, 15 in a second and 24 in a third.
* **What this size can see.** Made-up moments with those spreads were put through the same
  reading, for five sizes between 36 and 117 moments, all just under 4 hours. 36, 54 and 72
  see about as much, and more moments see less. 72 gives the best margins for lines 1 and 2.
  * It finds, 8 times in 10, true differences between moments of **about an eighth of a
    play's spread: 2 points in a second fight and 3 in a third**. Differences of 2 in a
    third fight it finds only about 3 or 4 times in 10.
  * With nothing there it passes 5 times in 100, and also when only the groups differ.
* **Is a difference of 3 likely? About even, I think.** A tenth of the party's hit points is
  worth 11 points before a fight. Standing back for a turn may save one hit, or half of one:
  about 3 to 6 points at best, less what the wizard gives up. So a fail on line 3 can mean
  "too small to see", and then I say that and not "there is nothing". Twice the hours would
  bring the 3 down to about 2.
* **These numbers stay as they are from here on.**
* **Checked on the Mac already**, on 6 moments from other seeds: the same dice give the same
  day twice, B ends the turn on its square, C does nothing, and a restart plays nothing twice.
  A few raw results of those 6, with 2 or 3 plays each, were seen while building. Their
  seeds, 38,900,000 to 38,900,200, are not used again.
* **Time:** about 3 hours and 40 minutes on the desktop with 10 processes, from the trial.
* **It can carry on.** A moment is played in two parts, each a line in the file when it is
  done. A restart skips those. Stopping loses at most the 10 parts being played, about 10
  minutes.
* No moments or plays are added after the scores are seen. A moment that breaks is counted
  and shown, before any score.
* Standard libraries only: Python, numpy and scikit-learn. No local model. One process on
  the Mac, for building it.

## Result, 2026-12-25

**Passed: all three lines hold.** 68 moments (two of the nine groups had only 6), 21,760
plays, none broke. Played on `ef9cda49`, database 705eb5e0, in 3 hours and 22 minutes.

| line | what came out | holds |
|---|---|---|
| 1. sees the mistake put in on purpose | C less A: -2.54 ± 1.48 | yes |
| 2. sees nothing where there is nothing | A's halves: +0.30 ± 0.57 | yes |
| 3. tells single choices apart | the halves go together by +0.79; chance never did as well | yes |

**Where should the wizard stand? Can't tell.** Standing back less today: +0.50 ± 1.31.

| | B less A |
|---|---|
| level 1, 22 moments | +0.48 ± 1.34 |
| level 5, 22 moments | +1.22 ± 3.68 |
| level 10, 24 moments | -0.14 ± 1.09 |
| third fights alone, no price used, 22 | +2.08 ± 3.87 |

| in 100 plays | A, today | B, stand back | C, do nothing |
|---|---|---|---|
| the wizard fell | 26.3 | 24.0 | 29.8 |
| the fight was lost | 9.3 | 9.3 | 11.4 |
| heroes died | 47.0 | 45.8 | 56.9 |
| attacked that turn | 88.2 | 83.8 | 0.0 |

B ended the turn on its square in 93 of 100 plays.

### Looked at afterwards, not part of the pass

These were thought of after the result was seen.

* **Is line 3 a fluke of a few moments?** No. Halved another way, every other play, it is
  +0.77. Without the 10 biggest moments it is +0.45, and chance does as well about 1 time in
  1,000.
* **Each moment by itself:** standing back is clearly better in 12, clearly worse in 12, and
  neither in 44. Chance alone would give about 3 clear ones. So the average hides choices
  that matter, both ways.
* **Would choosing by it help? Not shown.** The better way was picked on one half of the
  plays and scored on the other: +1.04 ± 1.22 over what the AI does today. One moment, worth
  39 points, makes up more than half of that.

### What it means

Playing on from one moment does tell which of two choices was better. That is what this way
of learning needs. It has not been shown that an AI taught this way plays better: no AI has
been taught. The prices also stay as good as they are.
