# A move is paid for the foe it can reach (#2204)

A plan. Nothing is built. It changes what the AI's score pays for, so it waits until
Camille has seen the prices (#314).

## What is wrong

A square is paid by the best attack's ordinary damage from there, whoever is in reach. So a
square beside a foe with 3 hit points left is worth the same as one beside a fresh foe.
Heroes hit whoever is near, and the damage is spread out (#2177).

## The change

A square is worth the best attack from it **against the foes really in reach**, priced just
as the attack itself will be priced. Then the walk and the blow agree on who is worth hitting.

* The gain is still the difference between the new square and the one it stands on.
* `closes_distance` stays as it is. It is what keeps a creature walking when nothing is in
  reach.
* Creatures with Intelligence 1 or less are left alone. They go for the nearest.

## The danger

* **Time.** It is asked for up to 19 squares a move, for every attack. The price of an attack
  on a foe can be remembered for the round, so only "who is in reach" is new work. If a turn
  takes over 10% longer, it does not go in like that.
* **Size.** The new figure is about a foe's coming damage and the old one about hit points
  taken off. The new one can be bigger, so creatures may walk past free hits to get there.
  Count the free hits given away, before and after.

## How it is judged

* **This room's 20 fights**, before and after: how often a hero leaves a wounded foe (44%
  now), foes dead after two rounds (0.65 now), fights won (3 now). 20 fights can only show a
  big change in wins, so the first two are what to look at.
* **Whole days**, 1,200 a side, heroes and monsters apart, in the day score.
* The line is written here before anything is played.
