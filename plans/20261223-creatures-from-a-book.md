# A creature that is in an adventure and not in our compendium (#2001)

**What it fixes.** Some fights field a weaker stand-in because the page's own
creature has no code. The last boss of `pyramid` is the worst: the page is
worth 2,400 XP and we field 600.

## The code

* A creature gets `m9000001`, `m9000002` and so on. Its powers are
  `m9000001a0`, `m9000001a1`, as for any other creature.
* Same shape as today, so every tool that reads a code already works.
* **No clash:** the compendium's highest number is 115,940. Ours start at
  9,000,001. The build stops with an error if the compendium ever holds a
  number that high.
* The number is handed out once, in the numbers file below, and never reused.

## Where each part lives

| part | where | in the repo? |
|---|---|---|
| numbers: level, hit points, defences, speed, XP | one new file, `etl/book_creatures.json` | yes |
| what each power does, in our own short words | the same file, as the `spec` | yes |
| the code for each power | `content/monsters/level_NN/`, like the rest | yes |
| the creature's and powers' names | `modules/<m>/names.json` | **no**, git-ignored |

* The page is read by a person or by me, once. Nothing at play time opens the PDF.
* The file says which book page it came from by adventure folder and page number.

## Changes needed

1. **The build** adds the file's rows to `monster` and `monster_power`. No new
   table. It needs one rebuild, which is Control's.
2. **`db.localisation()`** also reads each `modules/*/names.json`. The build
   writes `names.json` from scratch, so ours must stay in a separate file. The
   build itself must not copy ours into it.
3. **`loader.pick` leaves these out.** A random fight must not draw them. If it
   could, every random fight we have on record would change.
4. The importer needs no change: it looks a creature up by name, and step 2
   gives it the name.

## The leak check

* It reads names through `localisation()`, so step 2 teaches it these too: the
  whole-tree check, the check beside a code, and the one on commit messages.
* The adventure check already knows most names from the adventure's own files.
* **To prove it:** put the boss's name beside its code in a scratch file and see
  both checks go red. Then take it out.
* Our words for a power are also checked against the page for copied runs.

## Somebody without the adventure's files

* They have the numbers and the powers and no name, so they are shown what they
  are shown today for any creature with no name on their machine.
* They cannot meet it: the scene that fields it is in the missing files, and
  random fights leave it out.

## Order

1. Build, names and `pick`, with an invented creature to prove all three.
2. The last boss of `pyramid`, then its helper creature from the same page.
3. Play that fight and compare its XP with the page.
4. The other creatures on #2001, dearest first.

**Hard part of the first boss:** it cannot drop below 1 hit point while a helper
lives, and it has a last stand that can blow it up. Both need reading against
what the engine has. If one does not fit, the row says so with a marker.

**Who does what:** the build and name reading are shared ground, so I write them
on my branch and Control rebuilds. The rows go wherever Control places them.
