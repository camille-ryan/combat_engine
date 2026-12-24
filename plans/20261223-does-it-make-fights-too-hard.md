# Do smarter monsters make the day too hard?

Written before any of its days were played. #2006.

## What changed

Many monsters never used their best attack. The AI thought it was worth nothing.
Four fixes: #2004, #2013, #2006, #2014.

Mostly monsters gain. 295 monster powers were touched, on 283 monsters. For heroes, about
80 of 2,999 powers changed price, and most went down.

## The run

| | |
|---|---|
| Before | `7a1fa350`: has #1988 and #2003, not the four |
| After | the end of the chain, `through-another` |
| Days | 200 at each of levels 1, 5 and 10, so 600 each way |
| Seeds | 31,000,000 up, by 100. The first 66 a level are part 1's days |
| Day sizes | `selfplay.FAIR`, which the party is meant to clear about half the time |
| Where | the desktop. Similar days ran at about 15 a minute, so about 80 minutes |

Both sides get the fixes, as they would in play. So it says how the day changes. It does
not say how much came from the heroes and how much from the monsters.

## What is counted

* **Days lost**, out of 100. This decides.
* Surges spent, and heroes dropped. Reported, and they decide nothing.

If a third of the days come out differently, the answer is good to about 5 days in 100.

## No line decides anything

This had a line at 10 more days lost in 100. Camille dropped it, 2026-12-23:

> *"A fully resourced party using optimal tactics should always beat a level appropriate
> challenge. That said, don't peg tests to it. If I'm not mistaken we are still working on
> BOTH sides, and so it's hard to assess progress? Let everyone use their full suite of
> abilities."*

So this run is reported and decides nothing. It started before that was said. The four runs
below answer the better question.

## The heroes are weak ones

Added before the run. Many dealt heroes hold a net or a whip over a better weapon (#2022,
being fixed). Both sides of this run have the same heroes, so the comparison is fair. But
how hard a day is will move once that is fixed. So the result is "with weak heroes", and no
fight size is proposed from it. The "after" side is played again on the fixed heroes first.

Also missing: a power that lets an ally attack (#2020, 32 monster powers), a trample that
picks its own distance (#2021), and a rogue's once-a-turn extra damage (#2033).

## Next: four runs, one side at a time

Written on 2026-12-24, before the first of these days was played.

**New is `1978bf6eb5524f3d877104bf949fcfb8ef84e4c3`**, the pushed master. Database 719ae719.

**How the two sides stay fair**

* Each side's AI is loaded as a copy of its own, in all four runs. So neither reads what the
  other has worked out. New against new under two labels: 60 of 60 days the same.
* The old AI against itself, with a memory of its own or a shared one: 58 of 60 days came
  out different, on an earlier commit. Its prices depend on what it looked at first (#2059,
  #2088). That moves single days a lot and the average by less than 60 days can show: -3.5
  surges' worth, give or take 9.6. So it always gets a memory of its own here.
* Every day saves a mark of everybody on the board at its first fight. The four must match.

**Known faults in both AIs**: each is paid twice for a charge (#2084), so charges are counted
by role. Neither sees most of a rogue's extra damage (#2033).

| heroes' AI | monsters' AI | |
|---|---|---|
| old | old | the start |
| old | new | what the monsters gained |
| new | old | what the heroes gained |
| new | new | play as it will be |

* **Old** is the yardstick: the AI of `a25d69ba`, which `scripts/frozen.py` loads. Rules,
  heroes and monsters are today's for all four. That file says when it may be replaced.
* **New** is the end of this chain, by commit, written here before the start.
* 200 days at each of levels 1, 5 and 10, so 600 a run and 2,400 in all. The same days in
  all four. Seeds 32,000,000 up, by 100. None are added afterwards.
* Shown: days lost, surges' worth, rounds a fight, heroes dropped, time a turn.

**How small a gap it can show**, from 1,200 such days on #1988:

| | likely range | a real gap this big shows up 4 times in 5 |
|---|---|---|
| days lost, of 100 | give or take 4 | 6 |
| surges' worth a day, of about 98 | give or take 4 | 5 to 6 |

A gap inside its likely range is called "too few days to tell", not a gain and not "no
change". Each level is shown, but has a third of the days: only about 10 in 100 would show.

## Result of the four runs, 2026-12-24

**600 days cannot tell the new AI from the old one, on either side.** That is not the same
as "no change": a real gap smaller than about 6 days lost in 100 could be missed.

All 2,400 days finished, none broke, and heroes and monsters matched at the start on 600 of
600. New is `1978bf6e`, old is `a25d69ba`.

| heroes' AI | monsters' AI | days lost of 600 | surges' worth a day | rounds a fight | dropped a day | days stopped early |
|---|---|---|---|---|---|---|
| old | old | 182 | 82.15 | 6.14 | 6.42 | 8 |
| old | new | 184 | 84.30 | 6.09 | 6.61 | 4 |
| new | old | 174 | 80.57 | 6.04 | 6.54 | 8 |
| new | new | 175 | 82.40 | 6.05 | 6.70 | 6 |

| what changed | days lost, of 100 | surges' worth a day |
|---|---|---|
| new heroes, against old monsters | -1.3, give or take 3.8 | -1.58, give or take 3.54 |
| new heroes, against new monsters | -1.5, give or take 3.8 | -1.91, give or take 3.58 |
| new monsters, against old heroes | +0.3, give or take 3.7 | +2.16, give or take 3.54 |
| new monsters, against new heroes | +0.2, give or take 3.5 | +1.83, give or take 3.22 |

Every surges' worth leans the way we want, and every one is inside its likely range. The
pairs share days, so they are not separate proof.

By level, one line of 24 is outside its range: at level 1, new monsters against old heroes
cost 6.65 more surges' worth, give or take 5.59. About one in 24 does that by luck. Against
new heroes the same line is +3.76, give or take 4.77. So it is not counted as a gain.

**The new AI thinks longer.** Seconds a turn:

| whose turn | old AI | new AI | |
|---|---|---|---|
| heroes | 0.25 | 0.33 | about 30% more |
| monsters | 0.16 | 0.23 | about 42% more |

Ten days ran at once, and another job shared the machine for the first few minutes. So the
seconds are high. The four runs were mixed together, so old against new is a fairer reading.

**Charges a fight**: heroes' defenders 1.52 to 1.59, monsters' skirmishers 1.52 to 1.58,
in all four runs. Both AIs pay twice for a charge (#2084), so this cannot show that fault's cost.

**What it does not say**: which fix did what, or how either side does once #2084 and #2033 are
fixed. The heroes dealt will change with later work, so these counts are not a baseline for it.
