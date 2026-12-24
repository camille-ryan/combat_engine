# Monsters that join a fight later (#2015)

**What it fixes.** Many pages keep some monsters out of the fight at first. Ours
mostly start them all together, which is a harder fight than the book's.

## The count, read off the pages of all 124 fights

SF is one of the six converted adventures; its folder's name is a printed word.

* **32 fights** have monsters who join after the start.
* **14 of them** already did, in the copies then waiting to go live.
* **18 did not, in any copy.** First counted as 19: pyramid C2's page has them
  there from the start.
* About 8 more are unclear: hidden at first, or waiting a moment. Not counted.

| how the 18 join | fights |
|---|---|
| **in a round the page gives, or we can work out** (7) | slaying-stone 11; thunderspire A2-1, H6, W4; pyramid P1, P2, D1 |
| **they hear the fight, or somebody calls** (6) | SF area 4, area 13; thunderspire C4, H3, H4, T2 |
| **a monster's own power brings them** (2) | slaying-stone 6, 7 |
| **one of their side falls** (1) | pyramid S2 |
| **a die rolled each round** (1) | pyramid S1 |
| **a hero opens a door** (1) | SF area 15 |

thunderspire W4 also has two who join once two heroes are bloodied.

## Step 1: the seven with a round. No code.

A foe can already say the round it joins (`at`). Write it in the seven, in the
waiting copies only. For W4 that covers one of its two groups.

## Step 2: "when", for the rest

A line of foes gets one new field, `when`, in place of `at`:

    {"count": 1, "name": "...", "when": {"hit_by": "<power ref>"}}
    {"count": 1, "name": "...", "when": {"fallen": 1}}
    {"count": 2, "name": "...", "when": {"bloodied_heroes": 2}}
    {"count": 4, "name": "...", "when": {"roll": 10}}

* `fallen` counts their own kind only.
* `roll: 10` is a d20 at the start of each round after the first, from the
  scene's own dice.
* **Two words of the first draft are gone.** "They heard the fight" is only a
  walk, so it is a round: squares off the map over speed, in `at`. "A power was
  used" had one fight, and the AI never uses that power (#2031), so those come
  by round too.
* Helpers cannot use `when`: a line of them comes by its round.
* A fight where every line waits is refused. It would never start.
* A word the loader does not know, or `when` beside `at`, is refused.
* Without `when`, nothing changes.
* **Not covered:** the door in SF area 15. A fight has no doors to open.

## Who decides

**The game does, by the page's rule.** Never the DM, the model or the combat AI.
Each rule is checked when its event happens. The group walks on through the same
code as today's waves, so it takes turns and is paid for the same way.

**If the party clears the board first:**

* A group with a round comes at once, as a wave does today (#1994).
* A group waiting on the die comes at once too: it was always coming.
* A group whose event can no longer happen does not come. The fight ends.
* Nobody is paid for a group that never came. That is already how it works.

**Which door the party used:** at C4 and SF area 4 the page changes who
joins. We do not know the door, so we use the page's first case and say so.

## What a saved game keeps

* The game saves between scenes, never during a fight. So a half-played fight
  has no groups to remember.
* The scene keeps a count of the dead by kind. A group that never came is not in
  it, so it is still there if the party comes back.
* A second visit now takes the dead out of later groups too (#2019).
* The save file does not change.

## What the DM and the player may be told

* **Before they join: nothing.** The group is left out of what the DM is given,
  not listed with "do not tell". The note "4 arrive in round 3" stays in the
  log for us.
* If the page lets the heroes hear or notice something first, that goes in the
  scene's `notices`, as now.
* **When they join:** the page's own words if it has some (`says` on the line),
  otherwise "More of them are here."
* The combat AI cannot see them either, since they are not on the board.

## Proof

* A driver on an invented scene, one group for each word: it is not on the board
  before its event, is there after, takes a turn, and is paid for once.
* A group whose event never happens does not come and is not paid for.
* Nothing the player or the DM is given names it before it joins.
* A scene without `when` gives the same board as before.
* Each of those broken on purpose and seen to go red.
* The 18 fights played before and after, same seeds.

## Not in this plan

* Monsters that run away or give up (#1873, #2016).
* Helpers (#2017), and a thing on the map that stops arrivals (#2018).
* Stand-ins at the wrong level (#1997).
