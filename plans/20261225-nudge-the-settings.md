# Which of the AI's settings are wrong? Whole days with the settings nudged (#1883)

Written 2026-12-25. **Nothing is built or run.** It differs from the outline Camille agreed to, so
it needs Camille's yes.

## Why not single choices

Trying options at single choices would have found almost nothing in a night: see the table at the
top of `plans/20261225-which-mistakes-cost-most.md`. A single better choice is worth about 1 point,
and luck in one play is 9 to 29.

A setting works on every choice of its kind, all day. If it is wrong, the small losses of 20 or 100
choices add up in one day's score. And every setting can be tried in the same days.

## What is played

* **Eight settings of the heroes' AI, each at half or at double** what it is today:

| setting | what it decides |
|---|---|
| `reserve_cost` | how hard it holds back a daily |
| `is_action_point` | how readily it spends an action point |
| `healing_given` | how much healing counts |
| `heals_the_dying` | how much getting a fallen hero up counts, on top |
| `threat_conceded` | how much it minds a free swing from a foe |
| `reach_gained` | how much it wants to be where it can attack |
| `leaves_melee` | how much a shooter wants to step away first |
| `is_power` | how much any attack counts, before its damage |

* **Before the night, a count and no scores:** how often half or double changes a choice. One
  that changes fewer than 1 choice in 100 is left out, and that is written here.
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

* **The margin for one setting in step 2: 1.3 to 2.0 points a day.** The first if pairs lie as
  far apart as in #2084's 1,200 pairs, the second if the two days of a pair have nothing in
  common.
* **For step 3: 1.7 to 2.6 points.**
* For the seven kinds in the plan before, one night had margins of 6 to 41.

## Pass marks

1. **A setting that does nothing** is drawn along with the eight, as a ninth. Its range must hold 0.
2. **A mistake put in on purpose:** 400 pairs, today's AI against one that likes ending its turn
   too much. It must be worse by more than its margin. If not, it stops there.
3. **Step 2:** a setting goes on if it is off by more than luck, counting that eight were tried
   (Holm's way, 5 in 100 for all together). None: it stops, and I say "none of the eight is off by
   more than about 2 to 3 points a day". That holds only for half and double.
4. **Step 3 decides.** The settings that went on, each at its better side, together against
   today's: better only if the whole range (95%) is above 0. Step 2's numbers claim nothing.
5. Nothing breaks, and the turn takes less than 10% longer.
6. **Then against other monsters**, before it counts as learned: an older AI, one that only goes for
   the nearest hero, and one with its settings shaken up. It must not be clearly worse against any.
   About 4 more hours, on another night.

**Passing puts nothing in the game.** Camille sees the result first.

## The odds I give it

A guess, **about 1 in 2** that step 3 passes. What speaks for it: the measured prices (#314) say two
of these are off already. An action point is worth about three surges and the AI counts one; a daily
is worth no more than a surge and the AI counts two. What speaks against: the last guess of 1 in 2 on
this issue was wrong, and an action point used at a poor moment gains nothing.

If a setting is truly off by 3 points, step 2 finds it 6 to 9 times in 10. That is worked out, not
tried. **Before the night, made-up days go through the same reading** to check it, as for the plan
before.

## What it can't do

* **It doesn't learn "it depends".** A setting is the same at every moment. The small test says
  that for the wizard's place it does depend. That is for the step after.
* **Both sides worse looks like nothing.** If half and double are both worse than today, the range
  holds 0. So "holds 0" means "today's may well be right", not "it doesn't matter".
* Only eight settings, and only half or double. What the AI can't see has no setting.
* The same four heroes, and today's monsters, until mark 6.

## How this is learning

It is reinforcement learning of the plainest kind: try settings, see who lives through the day,
keep what wins. It is close to a genetic algorithm with one generation, but the maths behind it
says how sure we are. A neural network comes after, where it has something to add: for "it depends
on the moment". It learns from many moments pooled, against a simple formula, and stays only if it
wins on moments it hasn't seen.

## Running it

* **No change to the game.** `scripts/selfplay.py` already takes other settings for one side.
* On a commit of master after tonight's push, noted here first.
* **Seeds of its own:** checks from 69,000,000, step 2 from 70,000,000, step 3 from 74,000,000.
* Kept for later: every day's draws, seed, score, and what the party had left before each fight.
* Python, numpy and scikit-learn. No local model, no graphics card.
