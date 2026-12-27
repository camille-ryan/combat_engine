# Scoring the AI by the day (#314)

Camille said yes to measuring on 2026-12-24 (#314), and to 0.25 for two dead as a starting
point. The game's AI does not change until Camille has seen the measured numbers.

**What the days play**, written before any of them: the AI and the game of `b2528fd1`,
which is live since tonight.
The AI in them does not have the changes made since: the choice of weapon (#2160), a shot
priced as a shot (#2162), the odds of finishing an enemy (#2168), free steps (#2169), damage
on a miss (#2170) and the bonuses that depend on the situation (#2173). So the prices are
the ones for how today's AI plays, and may move a little when those are in.
Seeds from 44,000,000, and the 500 new ones from 45,000,000. The tool is
`scripts/prices.py`. A magic item's daily use is counted apart from a daily power.

## What you asked for

* **A day** is won by surviving every fight. 1 with everybody alive, 0.5 with one hero
  dead for good, 0 if it is lost. *Two dead is 0.25, for now.*
* **One fight** is won by surviving it with as much as possible left for the next.

## The idea

Both fit in one number: **the day score the party can still expect.** After a fight, look
at what is left (hit points, surges, dailies, action points, who is alive) and how many
fights are to come. How do days like that usually end? That is what the fight was worth.

So nobody has to pick a price for a daily. Its price is how much the expected day score
drops without it. After the last fight, things left over are worth nothing. For the
monsters it is the same number, and they want it low.

## How the prices are measured

1. **Play days, and take supplies away by chance.** After each rest, heroes lose a random
   part of their surges, dailies and action points. Chance matters: a party that is low on
   surges has often had a hard day, and we would mix up the two.
2. **Write down what each hero has** before every fight, and how the day ended.
3. **Fit a standard, simple model** (scikit-learn) from what is left to how the day ends.
4. **Check it on 500 new days.** It must guess their endings better than a model that only
   knows the level and how many fights are left. If it can't, we stop and tell you.

**How many days:** about 2,500, which is about 2 hours on the desktop, plus half an hour
for the 500. That should price a surge to within about 1 point of day score out of 100, and
a daily or an action point to within about 2. This is a guess from made-up days. If a daily
turns out to be worth less than about 2 points, we will need more.

## What it would replace, in order

| | today | instead |
|---|---|---|
| 1 | the price for holding back a daily, a number set by hand | the measured price |
| 2 | the bonus for using an action point, also set by hand | the measured price |
| 3 | the old day prices: surge 1, daily 2, action point 1, death 10 | your day score |

Moves are weighed in hit points. The same model says what a hit point is worth, so a
daily's price can be turned into hit points too.

**One at a time.** Each is played against today's AI on the same 1,200 days, about 2 hours.
It goes in only if the day score goes up by more than its margin. The other hand-set
numbers stay as they are; this is not the big rewrite.

## What it can't tell us

* The days have the same four heroes (a fighter, a cleric, a rogue and a wizard), at levels
  1, 5 and 10, with three fights each. Other parties need their own check.
* The prices are for how the AI plays today. If it gets better at using dailies, they are
  worth more, and we measure again.
* In a real adventure the AI does not know how many fights are coming. Today it assumes
  four. That stays, for now.

## The learning test

The big run of the learning test (#1883) waits. Its pass line is in the old score, so it
needs a new line in the day score first.

## Played again, 2026-12-25

Written before any of the new days were played.

**The first 3,000 days don't count.** A hero who failed a third death save fought on, and
the day did not always count them as dead (#2193). So the prices read off them can't be
used, and neither can the check they passed.

* **The same measurement**: 2,500 days, and 500 new ones for the check. Same tool, same
  line: it must guess the new days better than knowing only the level and the fights left,
  by more than the margin.
* **New seeds**: from 48,000,000, and the 500 from 49,000,000. None are added afterwards.
* **What plays**: the code that is going live, with the AI that comes out of the odds days
  (`plans/20261224-the-odds.md`). They cleared their line, so it is `cf8184fb`: `da0c2eb3`,
  which goes live tonight, and the four fixes.
* **A new database too.** Twelve monsters get back a printed "resist all" that the import
  had dropped (#2083), about 40 a variable resistance and 67 half damage (#2202). It is
  705eb5e0. The first 3,000 days had 719ae719. So if a price moves, it
  can be from the dead heroes, the monsters, or the AI, and this run can't say which.
* **Two small faults are known and still in.** The AI counts all of a blow on a creature
  that takes half (#2211), and may skip 18 rows that want one hit and one miss (#2168).
  Both change what the AI picks, not what a hit or a dead hero costs, so the days stand.
* **Level 5 is looked at apart.** In the odds days the new heroes lost more days there, by
  just more than the margin. These days have one AI only, so they can't test that again.
  They show how level 5 stands beside the others, and that is all.
* **It also counts** the days where a hero who died is back in the next fight, and those
  where the dead are counted wrong. Both must be 0, or the prices are not read.

Tried on 60 days from seed 37,700,000, the same days each time:

| | a hero back after dying | the dead counted wrong |
|---|---|---|
| without the fix | 4 | 10 |
| with it | 0 | 0 |

### Result

2,500 days and 500 new ones, on `cf8184fb` and database 705eb5e0. **None broke, and no hero
came back from the dead.** Four days counted the dead wrong, where the line above said 0.
So the cause was looked for before the prices were used.

**The cause:** some items and powers give a few extra hit points for the fight. When the
fight ends they go, and the death line moves up with them. A hero who was only dying can
then be past it, and is written down as dead (#2212). Two of the four days were lost anyway
and score 0. The other two got half a point where they earned a whole one.

**What that does:** scored right, no price moves by more than 0.03. So the prices below are
used, with those days scored right. That is a step away from the line as it was written,
and it was taken after the prices had been seen.

| what one is worth, in points of day score | now | first days (#2193 in them) |
|---|---|---|
| a healing surge | 1.1, give or take 0.1 | 0.9, 0.1 |
| a daily power | 0.7, give or take 0.5 | 0.8, 0.5 |
| a daily use of an item | 0.0, give or take 0.4 | 0.2, 0.4 |
| an action point | 3.7, give or take 1.3 | 2.7, 1.2 |
| a hero, when all four stand | 40, give or take 4 | 45, 4 |
| a tenth of the party's hit points | 11, give or take 1 | 9, 1 |

The last two were not taken away by chance, so a hard day is mixed up in them.

**The check:** on the new days the guess misses by 0.161 with what is left known, and by
0.196 without. Better by 0.067 a day, give or take 0.022. Passed.

**Level 5, looked at apart:** its day score is 34, against 58 at level 1 and 42 at level 10.
Its prices are like the others': a surge 1.3, a daily 0.3, an action point 3.5, all inside
each other's margins. It is just the hardest day dealt. This says nothing about whether the
four fixes hurt it.
