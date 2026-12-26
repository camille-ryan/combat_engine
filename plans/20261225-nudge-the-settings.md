# Which of the AI's settings are wrong? Whole days with the settings nudged (#1883)

Written 2026-12-25. Camille was asked *"Can this run tonight?"* and answered: *"1. yes."*
**Nothing learned goes into the game before Camille has seen the result.**

The settings, the pass marks and the odds below were settled after that yes and before the run.

## Why not single choices

Trying options at single choices would have found almost nothing in a night: see the table at the
top of `plans/20261225-which-mistakes-cost-most.md`. A single better choice is worth about 1 point,
and luck in one play is 9 to 29.

A setting works on every choice of its kind, all day. If it is wrong, the small losses of 20 or 100
choices add up in one day's score. And every setting can be tried in the same days.

## What is played

* **Eight settings of the heroes' AI, each at half or at double** what it is today. Half and double
  because that is as far down as up, and far enough to change choices. No scores were looked at:

| setting | what it decides | choices it changes, of 100: at half | at double |
|---|---|---|---|
| `is_power` | how much any attack counts, before its damage | 8.1 | 9.5 |
| `hp_swing` | how much damage counts, against all else | 4.6 | 7.2 |
| `is_charge` | how much a charge counts, before its damage | 2.8 | 8.2 |
| `healing_given` | how much healing counts | 2.1 | 2.8 |
| `is_action_point` | how readily it spends an action point | 0.3 | 3.5 |
| `reach_gained` | how much it wants to be where it can attack | 1.7 | 2.1 |
| `threat_conceded` | how much it minds a free swing from a foe | 2.1 | 1.5 |
| `reserve_cost` | how hard it holds back a daily | 1.9 | 0.6 |

* **Counted on 30 whole days, 4,739 choices of the heroes, 158 a day.** So 1 in 100 is about 1.6
  choices a day. The first list also had `heals_the_dying` (0.1 and 0.3) and `leaves_melee` (none).
  They change too little to show anything, so the two that change the most took their place:
  `hp_swing` and `is_charge`.
* **Each day draws half or double for every setting by chance.** The same day, from the same
  start, is played again with every setting the other way round. The two make a pair.
* **What a setting does** is worked out from all pairs at once (a straight-line fit of the
  difference in day score on the eight draws).
* **The monsters play as today.** The score is the day score: 1 if all four live through the three
  fights, half for each hero dead, 0 if the day is lost. **No prices are used.**

## How many days, and what they can see

| | pairs | days | hours |
|---|---|---|---|
| 1. two checks of the tool | 400 | 800 | 1 |
| 2. all settings at once | 3,800 | 7,600 | 7.5 |
| 3. the better settings together, against today's, on new days | 2,400 | 4,800 | 5 |

About 13 hours, at the 1,000 days an hour of today's runs. It can be stopped and carried on.

**All numbers from here on are gain over today, unless they say "end to end".** End to end is double
less half. If the line is straight, the better end gains half of that over today.

* **Step 2, one setting:** margin 0.6 to 1.0 points over today (1.2 to 2.0 end to end).
* **Step 3:** margin 1.5 to 2.5 points over today.
* The first number holds if the two days of a pair go as much alike as in #2084's 1,200 pairs
  (they lie 38 points apart), the second if they have nothing in common (62). With eight settings
  nudged at once I expect to be nearer the second.

## What the whole night finds

Made-up nights, 100 of each, put through the script's own reading. The noise is that of the
1,200 real pairs.

| what is really there | gain over today | passes step 2 and step 3, of 100: pairs alike | nothing in common |
|---|---|---|---|
| nothing | 0 | 0 | 0 |
| one setting, 2 end to end | 1 | 19 | 2 |
| one, 3 end to end | 1.5 | 51 | 19 |
| two, 3 end to end each | 3 | 95 | 30 |
| one, 6 end to end | 3 | 95 | 64 |
| one, 10 end to end | 5 | 90 | 87 |

**So a gain of 1 point is mostly missed. One of 3 is found 30 to 95 times in 100. It is hardest when it is
spread over two settings. One of 5 is found about 9 times in 10.**

## Pass marks

1. **A setting that does nothing** is drawn along with the eight, as a ninth. If it comes out as
   something, the night stops after step 2. The line is where luck gets 1 time in 100. At 5 in 100 it
   stopped too many good nights in the made-up ones, which is where the 90 in the last row comes from.
2. **A mistake put in on purpose:** 400 pairs, today's AI against one that gives ending its turn 5
   points. It must be worse by more than its margin, or the night stops there. On 27 pairs from
   other seeds it was 20 points worse, give or take 15.
3. **Step 2:** a setting goes on if it is off by more than luck, counting that eight are looked at
   (Holm's way: with nothing there, some setting goes on in at most 5 nights of 100). None: the night
   stops, and I say "none of the eight is off by more than about 1 to 1.5 points over today".
4. **Step 3 decides.** The settings that went on, each at its better side, together against
   today's: better only if the whole range (95%) is above 0. Step 2's numbers claim nothing. The pairs stay
   as they are written here: no more are added.
5. Nothing breaks, and the turn takes less than 10% longer.
6. **Then against other monsters**, before it counts as learned: an older AI, one that only goes for
   the nearest hero, and one with its settings shaken up. It must not be clearly worse against any.
   About 4 more hours, on another night.

**Passing puts nothing in the game.** Camille sees the result first.

## The odds I give it

A guess, **about 1 in 3** that step 3 passes. What speaks for it: the measured prices (#314) say two
of these are off already. An action point is worth about three surges and the AI counts one; a daily
is worth no more than a surge and the AI counts two. What speaks against: the last guess of 1 in 2 on
this issue was wrong, and an action point used at a poor moment gains nothing.

## What it can't do

* **It doesn't learn "it depends".** A setting is the same at every moment. The small test says
  that for the wizard's place it does depend. That is for the step after.
* **It can't see a curve.** Half against double gives a slope. If today's number is near the best,
  the slope is about 0, just as for a setting that doesn't matter. So 0 means "today's may well be
  right, or it doesn't matter".
* **A share of days at today's settings would not help much.** For one setting, seeing whether the
  middle beats both ends has a margin of about 4 points with a third of all days spent on it. Step 3
  plays the ends against the middle anyway, for the ones that go on.
* Only eight settings, and only half or double. What the AI can't see has no setting.
* The same four heroes, and today's monsters, until mark 6.

## How this is learning

It is reinforcement learning of the plainest kind: try settings, see who lives through the day,
keep what wins. It is close to a genetic algorithm with one generation, but the maths behind it
says how sure we are. A neural network comes after, where it has something to add: for "it depends
on the moment". It learns from many moments pooled, against a simple formula, and stays only if it
wins on moments it hasn't seen.

## Why not learning from every decision, as chosen on 23 December?

That plan (`plans/20261223-learning-from-every-decision.md`) put learning from every decision before
tuning. It said a day gives tuning one number, and learning about 180. What has changed:

* **We now know what one choice tells.** Something better is worth about 1 point, and one play swings by 9
  to 29. The 180 numbers a day are there, but nearly all noise. Nobody had measured that.
* **Tuning got much cheaper.** The estimate then was 3 days, for trying settings a few at a time. With
  every setting drawn by chance in every day, each day counts for all eight, so it is one night.
* **It is not instead of it.** What depends on the moment can't be tuned. That is the next step: a
  simple formula against a small neural network, on many moments pooled.

## Running it

* **No change to the game.** `scripts/nudge.py` plays the night, and `scripts/selfplay.py` already
  takes other settings for one side. It goes from step to step, and stops, by itself.
* On master 6b5f8e0a, merged into this branch before the first play. The counts of changed choices
  above are from the master before it (0b238f9a), and were not taken again.
* **Seeds of its own:** checks from 69,000,000, step 2 from 70,000,000, step 3 from 74,000,000.
* Kept for later: every day's draws, seed, score, and what the party had left before each fight.
* Python, numpy and scikit-learn. No local model, no graphics card.

## What came out, 26 December 2026

**The new settings are not better than today's.** 6,603 pairs, none broke.

* **Step 1, the mistake:** found. 15.2 points worse, give or take 4.8.
* **Step 2:** double less half, each give or take 1.53. The one that does nothing came out at
  -0.94, within luck.

| setting | double less half | goes on |
|---|---|---|
| `is_power` | +5.78 | doubled |
| `is_charge` | -5.85 | halved |
| `hp_swing` | +3.91 | doubled |
| `threat_conceded` | +3.56 | doubled |
| `is_action_point` | -1.93 | no |
| `healing_given` | -1.68 | no |
| `reach_gained` | -0.87 | no |
| `reserve_cost` | -0.01 | no |

* **Step 3, those four together against today's: +0.23, give or take 1.84.** The mark was the
  whole range above 0. Level 1: +0.81 ± 2.98. Level 5: +0.31 ± 3.61. Level 10: -0.44 ± 2.95.
  Days lost, of 100: 32.0 against 31.8. Dead a day: 1.40 against 1.42.

**What it says:** one end is worse than the other, but today's does as well as the better ends. A
gain of more than about 2 points from these four, moved this way together, is ruled out.

**What it doesn't say:** whether a smaller step would gain a little, or whether one of the four
helps and another takes it back. They were only played together.

Mark 6, other monsters, was for a winner, so it is not played. Nothing goes in the game.
