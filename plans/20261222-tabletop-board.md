# Tabletop board: paper minis on a 3D table

Status: steps 1 to 8 built. Camille liked the feel. Next: step 9.

## Decided with Camille (paraphrase, chat 2026-12-22)

- Plays in the browser, with Three.js. A copy lives in the repo; no build step.
- Isometric view. Creatures are flat stands on round 1" bases.
- Art style: printed paper minis. Bold ink, flat color, white cut edge.
- Minis are modular. Change the gear and the mini changes.
- Players choose hair, skin and colors. Random until there is a picker.

## What the code says today

- `web/board.js` draws the board alone, from one snapshot.
- `web/anim.js` and `scripts/browser.py` rely on flat DOM tokens.
- `ActorDTO` sends size, creature kind and origin. It sends **no gear and no race**.
- `Gear` has it all: `weapons`, `stowed`, `shield`, `armour`, worn items by slot.
- Drawing or stowing a weapon changes `Gear`, so the next snapshot can show it.
- 1,466 of 3,142 monsters list equipment. They can share the PC parts.
- 121 weapons fall into 17 named groups. 55 races. 6 armours. 2 shields.

## How a mini is built

Server sends a recipe, not a picture:

    mini: { race, armour, shield, held: [{slug, group, hands}], worn: [slot/ref] }

The page stacks flat SVG parts on one canvas, back to front:

1. cloak
2. body (picked by build)
3. armour (picked by build and armour)
4. boots, belt, gloves
5. head, then helmet
6. shield
7. arms and weapons (pose picked by grip)

Then it draws the white edge around the **whole stack**, so it reads as one
piece of cut paper. The result is one texture, kept by recipe. Same recipe,
same texture; new recipe, new texture.

- Each body has fixed points: main hand, off hand, head, neck, back.
  A part snaps to a point, so one sword fits every body.
- Four grips: one hand, two hands, bow, casting.
- Races share about five builds. Race picks build, head and colors.
- Weapons draw by group first. A single weapon can get its own art later.
- Missing art falls back: weapon -> group -> plain shape. Never a blank.
- Stowed weapons show on the belt or back.
- Magic gear gets a color accent, not new art.

Monsters: ones with hands and gear use the same parts. Beasts, oozes and the
like get one cutout per creature kind.

## Rules to keep

- Art is original. Never traced or copied from the books.
- Files are named by ref or plain mechanical word, never a printed name.
- The server decides rules. The page only draws.
- Height is for show. The rules are flat.

## Steps

1. **Feel test.** Table, camera, bases, plain cutouts, one real recorded fight.
   Walk, hit, tip over on death. Old board stays, behind a switch.
   *Stop: Camille judges the feel.*
   Built: `web/table.js`, `web/minis.js`. Gear is **guessed** from class and
   role until step 2. Walls are low instead of fading. Not in `browser.py` yet;
   that is step 4.
2. **Recipe.** Built: `mini` on `ActorDTO`, filled by `api/mini.py` from `Gear`,
   the race, and a monster's printed equipment.
3. **Parts.** Built: every shape, head, armour and shield, and most weapon
   groups. Drawing another weapon changes the mini.
   *Stop: Camille judges the art.*
4. **Play on it.** Built. The flat board is hidden but still decides everything:
   `stage.js` copies its lit squares to the table, and a click on the table goes
   to the same code as a click on the flat board. Switch: "3D table" above the
   board, on by default. `browser.py` plays a turn on it.
5. **Looks.** Built. The "Looks" button on the table picks hair, hat, skin, beard and
   colors. Kept in the browser by class name, since the board deals new characters
   every fight. Not saved with a saved party yet: that needs a place in its file.
6. **Dice.** Built. Every attack and saving throw rolls a d20 on the table, showing the
   number the server rolled. Damage dice roll too, with the sum: "27 + 3 = 30 damage".
7. **Counters and glass walls.** Built. Each condition is a round counter by the base,
   four at most. A wall goes see-through while somebody is behind it.
8. **Action bar.** Built. Icons under the table for attacks, move, second wind, action
   point and end turn. The rest is in four trays. Grey icons say why on hover. #1879.
9. **More art.** Other builds, heads, worn items, monster cutouts, terrain.

Step 1 touches `web/` only. Step 2 also touches `api/`.

## What each monster looks like

`api/mini_shapes.tsv` has a shape for all 3,142, looked up in this order:

1. the card: 2,199
2. books in `resources/` and `modules/`: 133
3. the web: 362
4. nothing found: 246 from memory, 202 guessed

`scripts/shapes.py --find` searches the books again when new ones are added.
No monster manual is in `resources/`, and that is the biggest gap.
Most web answers rest on search summaries of fan sites, some about other editions.

## Open

- Is Blender worth it for walls and props? Decide after step 1.
