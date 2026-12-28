# The player picks whom (#2340)

79 hero rows take the nearest creature, or the first in the list, where the card lets the
player choose.

## How it is asked

* **The whole power is aimed at the pick**: the header says so, and it is a click like any attack.
* **The pick comes partway through**: `c.whom(pool, prompt, to=...)`. It lights the
  creatures on the map. With one to pick from, nothing is asked.

## How the AI answers

`to` says what is about to happen, and the AI goes by worth:

| `to` | the AI picks |
|---|---|
| `harm`, with the damage | who loses most by it: how much of what they have left, times what they would still do. So a kill comes first |
| `swing`, with who swings and with what | the same, by what that attack should take off them |
| `mark` (quarry, curse, a penalty) | the foe this hero's own basic attack does most to |
| `aid` (attack, damage, a free move) | the friend who deals most |
| `guard` (defences, hiding) | the friend with most to lose for each hit point left |
| `heal` | a friend who is down, then the one missing most |

The fallen are never picked for harm while another foe stands (#328). A mindless creature
takes the first.

## Order

1. At-will rows: p12663, p16235, p12866, p8233, p13042, p14100.
2. The other powers and features, then feats, then items.

## Marks, written before any run

* A rule in `drivers.py` for `c.whom`: every kind of `to`, with the right pick not first
  in the list. And one for the six rows, that the pick made is the one hit.
* 600 pairs of days: heroes' day score no worse than 3 down. More than 5 up goes to
  Camille first.
