# Fights on the page's own map (#2297)

A plan. Nothing is built.

## What I found

**123 of our 125 fights have a map on the page.** I looked at every page of the six books.

| book | fights | with a map |
|---|---|---|
| SF | 24 | 24 |
| `slaying-stone` | 10 | 10 |
| `thunderspire` | 27 | 26 |
| `pyramid` | 34 | 33 |
| `keep` | 20 | 20 |
| `stonefang` | 10 | 10 |

The two without are `pyramid`'s first fight and the demon that breaks a rest in `thunderspire`.

The seven maps I looked at closely all have squares, and letters where the foes start.

**The board can already hold most of it, square by square:** walls, rough ground, deep water,
height, light, locks, and what the floor is made of.

**The computer can't walk around walls yet.** It goes by straight-line distance, as if they
weren't there. I tried one real map, `slaying-stone` 5, 20 fights each way:

| board | won | stuck for 41 rounds, counted as lost |
|---|---|---|
| today's plain room, no gate | 20 | 0 |
| the page's map, gate open | 20 | 0 |
| the page's map, gate shut | 17 | 3 |

In all 3 the last foe stood on one side of the gate and the heroes on the other. There was
another way round. In the trial the doors stood open, and I left out that rats fit through the bars.

## 1. What a scene holds

Rows of letters, one letter a square, and a key. This one is made up:

```
"map": {
  "rows": ["#########",
           "#p..#..a#",
           "#p..+...#",
           "#p..#~~a#",
           "#########"],
  "key": {"a": "Cave Rat"}
}
```

`#` wall, `.` floor, `+` door, `~` deep water, `:` rough ground, `p` where the party starts.
Other letters are in the key: a foe, a statue, a pit. A person can read it and mend it.

The loader refuses a map with uneven rows, a letter with no meaning, too few places for a side,
or a foe that can't reach the party any way at all. A door or a gate counts as a way.

A scene with no map gets the same board as today, square for square.

## 2. What has to change, and where

| what | where |
|---|---|
| the map in the scene, the board built from it, where everybody starts | `story/`, mine |
| rooms over 24 squares. At least four need it: about 26, 30, 31 and 32 long | `story/`, mine |
| **walking around walls** | `policy/`. Needed before any map with rooms goes live |
| **a door that opens and shuts.** There are locks, but no plain door to open | `engine/`, Control gives it out |
| drawing it: bigger boards, doors, water, height | UI |

Left for later: attacking from higher ground, and climbing (#2200).

**Doors and thin walls** are often drawn on the line between two squares. Our walls fill a
whole square, so such a door or wall takes up one square beside the line.

## 3. Three fights by hand first

| fight | why this one |
|---|---|
| SF's first fight, on the road | outdoors: trees and rocks, no rooms. Works without the walking fix |
| `slaying-stone` 5 | rooms, two doors, a gate and a lever. Helps #2223 too |
| `pyramid` P3 | deep water, rope bridges and ledges 10 feet up |

Each is played 20 times on the old board and 20 on the new. I report wins, dead heroes, rounds
and stuck fights. Then UI and Camille look at it on the 3D table.

## 4. Reading the rest

1. **Cut the map out and find its squares** with ordinary picture code. In a first quick try
   that worked on about half of the maps that are pictures of their own. The two small books are scans,
   where the map has to be cut out of the page first.
2. **Name each square.** Three ways, scored against each other:
   - me, by eye, one map at a time;
   - a small ordinary classifier (scikit-learn), taught on squares done by hand;
   - a picture model on the desktop. None is installed. I pick one that fits 16 GB and ask
     Control before downloading it.
3. **Score square by square** on maps the reader never saw, one whole book at a time. Walls and
   doors are counted apart, because most squares are plain floor. A reader that calls everything
   floor or wall is the score to beat.

For our six books, by eye may be enough. The machine reader is for a book somebody drops in.

## 5. A page with no map

A room made from the page's own words: its size, and what stands in it. If the page says nothing
of either, today's room stays.

## Order

1. The map format and SF's road fight.
2. Walking around walls, and doors. Then `slaying-stone` 5 and `pyramid` P3.
3. The reader, scored on those and on more maps done by hand.
4. The rest, one book at a time, with the numbers before and after.
5. The two fights with no map.

Maps and page pictures stay in `modules/` and `logs/`, which git doesn't track.

## One question for Camille

Many maps show several rooms, with foes in rooms the party hasn't opened. **Do they all come at
once, as now, or wait until they see or hear the party?** I would let them wait, unless the page
says otherwise. That is closer to the page. It probably makes those fights easier, because the
foes come a few at a time.
