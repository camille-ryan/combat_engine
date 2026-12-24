# A scene names the traps its page prints (#2002)

**What it fixes.** A page's XP counts its traps. Our scenes cannot list them, so
play arms up to two random ones and the fight is worth less than the page says.
This is behind about half of the 32 fights that do not match.

## In a scene

    "traps": [{"name": "...", "count": 2}]

* `name` is the page's word, or a code such as `t:140`. It is looked up as a
  creature's is, but only among traps.
* A name that finds nothing is **said out loud** and nothing is put in its
  place. A random trap is not what the page meant.
* Allowed on fights only. Any other kind of scene refuses it.

## In play

* **A scene that lists traps gets those and no random ones.** A scene that lists
  none is dressed exactly as today.
* `terrain.arm` gets one new option: which printed trap. Today it can only pick
  by level. Left out, it does what it does now, so no other board moves.
* Traps go between the two sides, on free squares, picked from the scene's own
  dice. We do not copy the book's map.
* A trap with no attack or damage we could read is **not armed, and says so**.
  Of the 16 kinds found, seven are like this. They need reading by hand.

## XP

* The database has no XP column for traps, but the printed figures match a
  creature of the same level on every one checked. So the price is worked out
  from level and rank, as for creatures.
* It is paid when the fight is won, for traps that were armed. Not for ones we
  skipped.
* It counts toward the page's total in `play.py --cast`, so that check gets
  stricter, not looser.

## The importer

It sees traps in the page's list and drops them as "not a creature". It will
write them to `traps` instead.

## Proof

* A driver with an invented scene: the named trap is the one on the board, no
  random one is, its XP is paid once and only on a win, an unknown name is said,
  and a scene with no list is the same board as before.
* Each of those broken on purpose and seen to go red.
* The 124 fights counted again, before and after.

## Not in this plan

* A room of traps with no creatures (#1995). A fight with nobody in it ends at
  once, so it needs its own answer.
* Trap kinds missing from the database: 3 in `keep`, and the mirrors and statues
  in `thunderspire`. They could use the numbering from #2001 later.
* Fire that spreads (#1998).

**Outside `story/`:** `content/terrain.py` for the one new option. That file is
shared, so Control says what check it owes.
