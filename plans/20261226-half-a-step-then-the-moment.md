# Half a step, then settings that depend on the moment (#1883)

Written 2026-12-26, after the settings night. **Nothing here is built or run. Camille sees it first.**

## In short

1. **Night A, about 5.5 hours:** the same four settings, moved half as far, against today's AI.
2. **Night B, about 9.5 hours:** eight settings that change with the moment, such as "hurt" or "last fight
   of the day", ending against today's AI.
3. **The small neural network waits.** On one night's data it finds less than a plain formula does. It gets its turn
   if night B shows that the moment matters.

This changes the outline Camille said yes to. There the formula and the network came next.

## Night A: half a step

**Why.** Doubling or halving the four settings came out even with today's (+0.23 ± 1.84). But the other
ends were clearly worse. If the score is a round hill, that puts the top between today's and the
better end. Worked out from last night's numbers, the gain halfway would be **2.4 points, give or
take 0.6**. If the hill is flat on top, the gain is 0. Last night can't tell a round hill from a
flat one.

* Attacks, damage and free swings count 1.41 times as much as today. Charges count 1.41 times less.
* **3,600 pairs of whole days against today's AI**, 1,200 at each of levels 1, 5 and 10. The margin will be
  about 1.5.
* **Better only if the whole range (95%) is above 0.**

| true gain | passes, of 100 |
|---|---|
| 0 | 2 |
| 1 | 26 |
| 1.5 | 50 |
| 2.4 | 89 |
| 3 | 97 |

**My guess: a bit under 1 in 2.** The round hill is a guess about the shape, and nothing has tested it.

## Night B: settings that depend on the moment

Today each setting is one number at every moment. Night B gives eight of them a second number for a
kind of moment. A first list, to be cut to eight by counting on 30 days how many choices each
changes, before any score is seen:

* damage and free swings, when the hero is under half hit points
* charging, in the first round
* a daily, an action point and healing, in the last fight of the day
* healing, when the friend is under half
* wanting to be in reach, for heroes who fight from afar

**How it is played:** the way of last night, with one thing changed. **Every setting is drawn at half,
today's or double**, not only at the ends. So today's value is there from the start, and the bend of the hill
is seen as well as its slope.

* Part 1: 3,800 pairs, all eight at once. A ninth that does nothing is drawn along.
* Part 2: 2,400 new pairs. What went on, each at the top of its fitted hill, against today's AI.
* It starts from whichever AI won night A.

Made-up nights, 400 of each, with last night's noise:

| what is really there | most to win | passes, of 100 |
|---|---|---|
| nothing | 0 | 0 |
| four settings off by half a doubling | 1.4 | 4 |
| one off by a doubling | 1.4 | 27 |
| two off by a doubling | 2.8 | 70 |
| one off by one and a half | 3.1 | 78 |
| four off by a doubling | 5.6 | 99 |

**So a gain of 3 is found about 3 times in 4, and a gain of 1 is mostly missed. My guess that it passes:
1 in 4.**

## Why not the formula and the network now?

They would learn from single choices: today's pick against another, each played on once, at 30,000
moments. That is about 9 hours. Made-up nights with the real plays of the small test (68 moments), and
then whole days against today's AI:

| how much choices differ | how much of it can be seen on the board | formula passes, of 100 | network |
|---|---|---|---|
| as in the small test, its largest moments aside | a fifth | 1 | 1 |
| the same | half | 16 | 1 |
| twice that | a fifth | 53 | 2 |
| twice that | half | 100 | 2 |
| four times | half | 100 | 80 |

* **One play swings by 9 to 29 points, and a choice is worth about 1.** So it takes far more moments
  than one night has. With four times the moments, the second row goes from 16 to 94 for the formula.
* **Fewer things to look at helps most.** Given 16 inputs that include the right ones, and not 188, the
  formula passes 100 times in that same row. Night B would tell us which ones those are.
* The network's numbers are from a quick try: one small size, 5 made-up nights a row. With less in the
  data it did harm: about 2.5 points a day, by following luck.
* All of it rests on 68 moments of one kind, the wizard's place. Other choices may differ more.

## Pass marks, for both nights

1. Night A's mark, and part 2 of night B: the whole range (95%) above 0.
2. The setting that does nothing comes out within luck, or night B stops after part 1.
3. In part 1 a setting goes on only if it is more than luck, counting that eight are looked at (Holm).
4. Fewer than 1 pair in 100 breaks, and a turn takes less than 10% longer.
5. No pairs are added after scores are seen.
6. A winner is then played against other monsters: an older AI, one that goes for the nearest hero, and one
   with its settings shaken up. It must not be clearly worse against any. About 4 hours.

**Passing puts nothing in the game.** Camille sees the result first.

## When we stop

* **Night A fails:** no more tuning of these four settings. Night B still goes, from today's AI.
* **Night B fails** (nothing goes on, or part 2 does not pass): **we stop teaching the heroes this way.**
  I say what size of gain is ruled out. Neither night is played again with other numbers.
* Then two roads are left, and Camille picks: fix mistakes by hand as they are seen in play, or
  teach the monsters, where nobody has looked yet.
* The network could still be built as something to show, since Camille wants that. Then it is
  called that, and is not promised to play better.

## What it can't do

* Only the same four heroes, and today's monsters until mark 6.
* A choice that only pays off together with another is seen only if both are among the eight.
* The guess of 2.4 for night A leans on last night's scores. That is why it is played on new days.

## Running it

* Desktop, 10 jobs, at the 667 pairs an hour of last night. No local model, no graphics card.
* Seeds not used before: night A from 76,000,000, night B from 78,000,000 and 82,000,000.
* On one commit of master, noted here before the first pair: the next update if it is live by 20:00,
  with its new database, and a2fd7c23 if not. Both show on the live page (#2257).
* **The guess of 2.4 ± 0.6 comes from days on 6b5f8e0a**, an older game. Both sides of a pair always
  play the same game, but the hill may have moved a little since.
* Night A is built (`scripts/nudge.py --night half`) and tried on 3 pairs. Night B still needs settings that can look at
  the moment, for training only, and the three-way draw.
