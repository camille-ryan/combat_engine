# Traps that hit an area, or shoot (#2075)

Written 2026-12-25. Only a plan: nothing is built. It needs one rebuild of `game.db`, which is
Control's.

## What is wrong

A trap on our board only ever attacks who stands on its own square. Most cards say more.

**Played, 180 drawn fights, 60 at each of levels 1, 5 and 10:**

| the trap | how many | attacked at all |
|---|---|---|
| has its own turn, and its card has a burst, a blast or a shot | 34 | 2 |
| has its own turn, the others | 30 | 0 |
| goes off when stepped on, and its card has a burst, a blast or a shot | 28 | 10 |
| goes off when stepped on, the others | 90 | 44 |

So a trap with a turn of its own does almost nothing: 2 of 64. The page's XP counts them.

**Read off the attack line of all 631 cards** (by a search, checked by reading 24 of them; the
older and the newer layout are written differently):

| first attack | cards |
|---|---|
| melee | 253 |
| close burst | 152 |
| ranged | 69 |
| close blast | 50 |
| area burst, wall or path | 10 |
| the shape isn't in that line, or is special | 51 |
| no attack roll at all | 46 |

So **about 281 cards reach past their own square**. The issue says 315 and 79, from words
anywhere on the card.

**A second gap, found on the way:** 172 cards of the newer layout print an attack bonus that the
import doesn't read. 9 of the older ones too. A trap without one can't be put on a board, so a
page that names it gets nothing but a note.

## What to build

**1. The import reads the attack line** (`etl/build.py`, new columns on `trap`):

* `shape` (melee, burst, blast, ranged, area), `size`, `range`, and `aims` (creatures, enemies,
  or whoever set it off). Empty where the card doesn't say it plainly. No guessing.
* the attack bonus and defence of the newer layout, from the same line, and flat damage
  ("8 damage", 12 cards).
* A count of each goes in the build report, so that a later break shows.

**2. The engine fires the shape** (`engine/traps.py`, called by `content/terrain.arm`):

| shape | who is attacked |
|---|---|
| burst | everyone within its size of the trap's square, in line of effect |
| blast | the block beside the trap that faces the creature chosen as for ranged |
| ranged, area | one creature in range and in sight, by chance; an area is centred on it |
| melee, on its own turn | one creature within its reach, by chance |
| melee, when stepped on | whoever stepped on it, as today |
| empty | as today |

* **By chance, because a trap has no mind**, and where cards say how they choose, most say so.
  Its own dice, so that the board's other rolls stay the same.
* **"Creatures" means monsters too.** "Enemies" means heroes, since the trap came with the
  monsters. By a rough search 185 burst and blast cards say creatures, 14 enemies.
* A shape that finds nobody does nothing. Each attack rolls by itself; damage is rolled once, as
  for any burst.

**3. The AI knows it** (`policy/doctrine.py`): what a found trap costs is asked for its own
square only. It has to be asked for every square the trap can hit, by the same function the engine
fires with, so that the two can't disagree. Monsters and heroes alike, and only for found traps.

**4. The page** shows a found trap as one square. The area is UI's to draw; the squares would be on
the wire. I ask UI first.

## Order

* 2 and 3 first, on hand-set shapes, so that they can be checked without a rebuild.
* Then 1, on a copy of the database in my scratch folder. The real one is Control's to rebuild.
* The two scenes that list t:475 have the earthquake as its own part of the scene now. If the trap is still on
  their lists, it would then hit twice. Story checks that before it lands.

## How it is checked

* Rules in `drivers.py`: a burst hits all in it and nobody outside or behind a wall; a shot takes one
  in range; "enemies" spares the monsters; a delayed trap does nothing; one that is stepped
  on still goes off once.
* **The 180 fights again, same seeds.** Of traps with their own turn, at least half attack.
  Nothing breaks.
* **How much harder it gets, before and after:** fights won, heroes down and dead, damage by
  traps to heroes and to monsters. **No pass line on winning:** traps are paid for as a standard
  monster already, so harder is what the page means. But if heroes win 5 fights fewer in 100, or
  more, Camille hears it before it lands.
* Recorded fights that change are recorded again by Control, with a reason each. One in
  which a trap goes off would settle #2074 too.

## Left out, each its own issue

* The second and later attacks of a trap (#2110).
* Half damage on a miss: 153 cards say so. `traps.fire` does nothing on a miss.
* When it wakes: 26 cards roll initiative only once somebody comes near. Ours is awake from the first
  round, but reaches no farther than its card says.
* A blast that turns by a die roll, a burst that starts on a random square, traps that move.
* Pushes, falls and the rest of the hit line.

## Not known yet

* How hard fights get. No play has been tried with the shapes on.
* Whether the 51 unread shapes can be read. I would leave them as today.

## Changed on 25 December, after the code and before the fights

Story read the cards of our adventures and found that most traps with a turn of their own wait for
a trigger. Ours acted from round one. So now:

* **A trap sleeps until its trigger**: somebody within the distance its card says, or on its own
  square. A trigger we don't play (a door, a lever) reads as its own square. Late, never early.
* **The new columns** `spares`, `wakes` and `woken_by` hold the kinds left out, the distance, and
  whether only heroes set it off. A hero has no kind, so one of a spared kind is still hit.
* **A scene can say otherwise**: `traps.wake` and `traps.spare_foes`. #2250.

**The marks, written before any of the fights was played.** Control asked for both, so that a trap
that wrongly never wakes still shows:

1. *Of the traps with their own turn that woke, at least half attack.* This is the one that decides.
2. *Of all traps with their own turn, how many attack*, beside the 2 of 64 from before. No mark:
   a trap whose plate nobody steps on is right to do nothing.

**One adventure fight is played as well: W9, the one that lists t:131, t:135 and t:137.** 60 seeds,
the same in all three ways:

1. as on master today, with the trap table of today;
2. this branch, with the general rule: they wait for a step on their own square;
3. this branch, with all of them awake from the first round and sparing the scene's monsters. That is
   how its page has it.

t:131 prints no damage, so it is never laid, and the fight has two of the three. No mark: harder
because the page says so is fine. Our one board has no separate rooms, so way 3 may be harder than
the page.

## What came out, 25 December evening

On e183a518, which holds master 6b5f8e0a. Nothing here was changed after the first fight.

**180 drawn fights, 60 at each of levels 1, 5 and 10:**

| | master | this branch |
|---|---|---|
| traps with their own turn | 64 | 77 |
| of those, awake | 64 | 58 |
| **of the awake, attacked** (mark: half) | 2 | **41, or 71 in 100** |
| of all with their own turn, attacked (no mark) | 2 | 41, or 53 in 100 |
| trap damage to heroes, a fight | 0.9 | 8.6 |
| trap damage to monsters, a fight | 1.4 | 5.2 |
| fights won | 170 | 170 |
| heroes down, all fights | 292 | 292 |
| heroes dead, all fights | 58 | 66 (+0.04 a fight, +/- 0.11: can't tell) |

The mark is met. More traps can be drawn now, so the two sides don't always have the same trap.

**W9, 60 seeds, five heroes of level 6:**

| | 1. master | 2. general rule | 3. as its page has it |
|---|---|---|---|
| won | 60 | 60 | 55 |
| heroes down, a fight | 0.97 | 1.10 | 3.42 |
| heroes dead, a fight | 0.15 | 0.15 | 0.63 |
| damage to heroes, a fight | 163 | 168 | 227 |
| trap damage to heroes, a fight | 3 | 17 | 58 |

With the general rule W9 is about as easy as today. As its page has it, it is clearly harder. That
needs the scene to say so, which is the second half of #2250.
