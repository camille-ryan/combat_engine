# A monster leaves a fallen hero (#2205)

Built on `leave-the-fallen`, on top of `cf8184fb`. Not measured. It waits for the price days
(#314) and the charge fix's monster moments (#2084).

Camille, #328:

> *"Enemies using attacks should not take downed PCs into their calculations at all."*
> *"Entities should generally not attack downed entities directly."*

## What changes

* **Nobody walks to the fallen.** Somebody down is left out when a creature picks where to
  stand and whom to go for. One that gets up again by itself still counts.
* **A blow at only the fallen earns no flat points.** That holds for a power, a charge and
  finishing a helpless creature. A blast that also hits somebody standing is as before.
* **With no hero standing, the fallen count again.** Otherwise the monsters would stand
  about until the round limit, and a lost fight would not be scored as lost.
* A card that makes its creature finish the fallen does it in its own text, and that is
  untouched.

## How it is judged

It changes the monsters only: a monster at 0 is dead, so heroes have nobody to leave.

1. **The 20 fights of #2177's room, before and after**, seeds 1 to 20, both played afresh on
   today's code and database. Story's old 20 can be split by cause, and that was done before
   any new play:

   | damage into the fallen, of all the foes dealt | |
   |---|---|
   | aimed only at the fallen, with others standing | 13.3% |
   | aimed at the fallen, with nobody standing | 9.3% |
   | a blast that also went for somebody standing | 0.1% |

   **The first must drop below 2%.** The second is left as it is on purpose, and may even
   grow. This plan first said "all of it below 8%", which the second alone goes past, so
   that line was wrong and is replaced here. Wins are shown, but 20 fights can't judge them.
2. **1,200 whole days**, new monsters against old, the same days. Written before the run:
   * nothing breaks, and no more fights reach the round limit than before;
   * a turn is less than 10% longer;
   * **the day score may go either way.** Monsters that go for the standing win more fights.
     Heroes who are down die less often. I expect fewer dead heroes and a party that is
     worn down more, and can't say which weighs more.

Camille has ruled on how it should play, so a small loss for the monsters doesn't stop it.
A day score up by more than 5 for the party does: then we ask first.
