# Bringing a dead hero back (`x0_27`)

Plan only. No code yet. Camille, 2026-12-25, on #2198:

> *"I think by defualt, it ends unless someone living in your party has the
> raise dead ritual and the money for it."*

## What the pages say

| question | answer | from |
|---|---|---|
| cost | 500 gp each time; 5,000 for a paragon hero, 50,000 for epic | the card |
| level and price | 8; 680 gp to buy it | the card |
| time | 8 hours | the card |
| limits | part of the body, dead 30 days at most, the soul free and willing | the card |
| comes back | as after an extended rest, with -1 to attacks, skill checks, saves and ability checks until three milestones | the card |
| roll | none | the card |
| who can learn it | a hero with `f159`, of the ritual's level or higher. Seven class features give it: cleric, wizard, druid, bard, invoker, psion, artificer | our database |
| others | some feats do for its kind of ritual; `f3710` counts the hero as two levels higher | our database |
| learning it | own a book with it (680 gp), study it for 8 hours, and keep the book at hand | compendium, table Glossary, the entries on rituals and on the book they go in |
| a scroll | anybody may use it, whatever the ritual's level; half the time; the 500 gp is still paid; used up once done, and nobody can learn from it | the same, the entry on scrolls |
| broken off | nothing is spent but the time, and the scroll is not used up | the same |

So a party below level 8 has two ways, and our adventures print both:

- **A scroll.** One lies in a library in the pyramid, with 500 gp of what it needs.
  Our copy turned that into treasure and left the scroll out.
- **Somebody in town.** A priest in SF's village knows it. Someone in
  slaying-stone does it if the party brings the body and pays.

**Money is no bar.** By the treasure table each hero has found about 750 gp by
level 2, before spending.

## What stops it today

- `Campaign.bury` drops a dead hero's sheet as soon as the fight ends.
- No hero holds a ritual. `f159` does nothing, and buying a ritual isn't offered.
- Nothing carries the -1.

## Steps, each its own commit

1. **The dead wait before they are buried.** `bury` moves the sheet, who they
   are, who plays them and their place in line to `Campaign.dead`, with the
   rest they died at. It is saved. Everything that counts heads still counts
   the living. Nothing else changes yet.
2. **`raising.way(campaign)`**: who could do it and what is missing: the
   ritual, the level or the money. One answer, read by the runner and by UI's
   "is the story over".
3. **Doing it.** Offered where an extended rest is allowed, before that rest.
   It takes the night. 500 gp comes out of the party's coins, shared as evenly
   as they can pay. The hero goes back in at full hit points and surges.
4. **The -1.** A count on the sheet, 3 to 0, one off at each milestone. It has
   to be its own count, since the party's starts again at each long rest.
5. **Getting it.** The scroll goes back in the pyramid's library. A shop that
   sells to the party sells the book to a hero who can learn it, and the scroll,
   at the same price.
6. **Somebody in town**, as something a scene offers with a price. Last, since
   it needs the party to go back there with the body.

Steps 1 to 4 and the pyramid's scroll make Camille's exception true. 5 and 6
make it likely.

## Our choices, not a page's

- The ritual (8 hours) and the rest (6) are one night. A scroll takes 4 hours
  and is the same night.
- The party carries the body. Nobody has to go back for it.
- 30 days is counted as 30 long rests.
- A soul held by a monster is not modelled. Two monster rows do that.
- Never done unasked with a player's hero in the party: they are offered it.
- Everybody dead is still the end. Somebody living has to do it.

## Does a scroll count?

Yes, by the page: anybody can use one. Camille can overrule it. Somebody in town
is not in the party, so by Camille's words the story ends before they could
help: only a hero's ritual or a scroll stops the ending.

## How it is checked

A rule in `drivers.py`: a hero dies in a real fight; the party with a scroll and
500 gp gets them back, with 499 it does not, and with a caster at level 7 it
does not; the -1 is on a real roll and gone after the third milestone; a saved
game keeps the dead. Then one played adventure with a death in it.
