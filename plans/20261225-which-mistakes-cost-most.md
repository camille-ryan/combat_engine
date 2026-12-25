# Which of the AI's mistakes cost the most? (#1883)

**Not run, because it would have found almost nothing.** `plans/20261225-nudge-the-settings.md`
takes its place.

Nights were made up from the real plays of the small test's 68 moments: 140 of each. Something
better was hidden in some of the choices, so that a kind cost 3, 10 or 20 points a day. This
is how often part B would have passed that kind, for four designs:

| choices a day | true cost a day | 4 options, 8 plays | 4, 16 | 3, 64 | 4, 64 |
|---|---|---|---|---|---|
| 19 | 3 | 1 in 100 | 1 | 2 | 3 |
| 19 | 20 | 4 | 4 | 15 | 17 |
| 49 | 3 | 1 | 1 | 3 | 2 |
| 49 | 20 | 2 | 2 | 6 | 7 |
| 111 | 3 | 1 | 1 | 2 | 2 |
| 111 | 20 | 1 | 2 | 3 | 4 |

With the one big moment let in, the best of these is 18. **Why:** a better option was worth 1.1
points on average, and one play swings by 9, 18 or 29. The odds of 1 in 2 further down were a guess
made before this, and were wrong. The limit: all 68 moments are about the wizard's place. Other
kinds may have bigger mistakes.

Written 2026-12-25. It takes the place of `plans/20261225-learn-where-to-stand.md`. Camille
agreed to the outline (*"yeah sounds good."*) and wants to see this plan and its pass marks
before anything runs. **Nothing is built or run yet.**

## The whole road

1. **This plan, one night:** try the heroes' best few options at choices of every kind, and find
   the kind where today's AI loses the most.
2. **Teach that kind.** A simple formula against a small neural network, on the same data. The
   network is kept only if it wins on moments neither has seen.
3. **Again with the better AI**, then the monsters, with the score turned round. Mindless
   monsters stay out.

This is reinforcement learning: the AI learns from how its own choices turn out in play. What
is taught in step 2 can be a neural network. Steps 2 and 3 get their own plans.

## The kinds, and how often each comes up

Counted on 36 whole days, 12 a level, heroes only. A choice can be of several kinds at once.

| kind | choices a day where it is open | level 1, 5, 10 |
|---|---|---|
| 1. whom to hit, with the same attack | 19 | 17, 18, 21 |
| 2. which attack, dailies aside | 41 | 33, 38, 51 |
| 3. a daily attack, or not | 49 | 35, 38, 73 |
| 4. help or heal, or not | 138 | 108, 127, 179 |
| 5. an action point, or not | 21 | 20, 19, 24 |
| 6. where to stand | 111 | 93, 109, 131 |
| 7. ending the turn too soon | 22 | 18, 22, 26 |
| all choices | 170 | 139, 157, 215 |

26 a day are none of these, such as getting up or searching. They are left out.

## One moment

* **A kind is drawn first, then a choice of that kind** by chance from the days played, so every
  kind gets as many moments. At most four moments come from one day.
* **Four options:** what the AI does today, and the three others of that kind it scores
  highest. For places, the three are at least two squares apart. If there are fewer, fewer.
* **8 plays of each option**, all on the same dice, to the end of the fight. Today's AI plays on.
* **The score** is the one from the small test: the day score, or what the prices expect of it.

## Finding the gain without fooling ourselves

The best of several noisy options always looks better than it is. So:

* The option is **picked on one half of the plays and scored on the other**, then the halves
  change places.
* **It has to lead today's by twice its noise in the first half.** If none does, today's
  option stays and the gain is 0. Tried on made-up moments: without that line, options that are
  a little worse on average came out as a loss of 0.3 a choice, where 0.75 could be won.
* This finds less than there is: in those tries between a tenth and a half of the best possible. So a
  number here is a floor.

**What a kind costs a day** = how often it is open × the gain at one choice. These don't add
up over kinds: a day has only so many points to win.

## How many, and what that can see

| | plays | moments |
|---|---|---|
| part A: all seven kinds | 43,000 | about 1,280, so 180 a kind |
| part B: the two costliest, on new days | 21,500 | about 640, so 320 a kind |

**About 10 hours**, at the 6,750 plays an hour measured in the small test.

* **Between the fights:** one play lies about 9 points from the next in a first fight, 18 in a
  second, 29 in a third. So first, second and third fights get about 1, 2 and 3 of every 6
  moments. Each fight is then counted by how often its choices really come up (36, 36 and 33
  of 105), so more third fights don't tilt the answer.
* **The margin** for one kind in part A will be about 0.3 to 0.7 points a choice. That is what
  the 68 moments of the small test say, and those were all of one kind. Times how often:

| kind | margin a day, at best |
|---|---|
| whom to hit, an action point, ending too soon | about 6 |
| which attack, a daily attack | about 12 to 15 |
| where to stand, help or heal | about 33 to 41 |

* **So one night finds only big things**, and for the last two only very big ones. Halving a
  margin takes four nights.

## Pass marks

**First, is the tool right?** Both must hold, or no other number is used:

1. **Nothing where there is nothing.** At one moment in five, today's option is entered a second
   time as if it were another, with other dice. Its gain must be within its margin of 0.
2. **It sees a mistake put in on purpose.** At 100 further moments, doing nothing for the turn
   must be worse by more than its margin.

**Then, is there something to teach?**

3. **Part A** ranks the kinds by cost a day. The two highest go on, whatever their margins.
4. **Part B decides, on its own moments alone.** A kind is worth teaching if the low end of
   its range (95%) is above 0, **and** its middle is at least 3 points a day. Below 3, whole
   days could not show the gain: 1,200 pairs of days have a margin of 2.4.
5. If both pass, the one with the higher low end is taught first.

**"Nothing big to find"** is when neither passes. Then I say so with the margins, and say
which kinds were too rough to judge. It does not mean that today's AI plays well.

Part A's numbers are never used to claim a gain, since the two were picked by them. No moments
or plays are added after the scores are seen.

## The odds I give it

Guesses. **About 1 in 2** that some kind passes. Most likely: an action point, a daily attack or
ending the turn too soon. Where to stand and helping come up so often that their margin may hide
even a real cost.

## What is kept for step 2

One line for each option of each moment, in `logs/`:

* what the AI saw: every measured fact it scores that option by, and its score;
* the board: who stands where, hit points, surges, what is still unused, conditions, whose turn;
* the option itself, its kind, and every play's outcome, not only the mean;
* the commit, the day's seed and the number of the choice, so that any moment can be set up again
  and asked something new.

## Known weaknesses

* **One choice at a time.** Two choices that only pay off together both look bad.
* **Today's AI plays on.** A good set-up it can't follow through looks bad.
* **Only options it already scores among its best.** A move it never rates is not tried. So the 3
  others of its kind are taken even when they score far below.
* **The prices** were measured on an older AI, with free potions in a few fights, and a hero's
  price not by chance. So the table is also shown for third fights alone, where no price is used.
* **The heroes are always the same four**, and today's monsters play against them.
* **The margins above are worked out from the wizard's place only.** A trial of 30 moments comes
  first. It says how long a play takes and how far plays lie apart, and nothing about any gain.

## Promised for step 2

What is learned is also played against other monster AIs: an older one, one that only goes for the
nearest hero, and one with its settings shaken up. A gain against today's monsters alone does
not count as learned.

## Running it

* On a commit of master from after tonight's push, noted here before the first play.
* **Seeds of its own:** part A from 70,000,000, part B from 72,000,000, the trial from 69,000,000.
  7001 to 7200 stay held back.
* It can be stopped and carried on, like the small test. Part B starts by itself only if marks 1
  and 2 hold.
* Standard libraries only. No local model and no graphics card.
