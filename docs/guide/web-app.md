# Web app

[Back to the README](../../README.md)

This is where a person plays: a board, cards and a log of what happened. The aim is for it to feel like sitting at a real table.

## The design

- **The server decides, the page draws.** The browser never works out a rule. It shows what the server says is legal, so the two can't disagree.
- **Few moving parts.** FastAPI on the server, plain JavaScript in the browser, no build step. The one library is Three.js, for 3D.
- **It is built to work without the names.** If the private name file is missing, players should see ID numbers instead of protected text. That still needs a full test before the game is shared ([#467](https://github.com/camille-ryan/combat_engine/issues/467)).

## The 3D table

Fights can be watched on a 3D table with paper figures on round bases.

- **Figures are built from parts:** body shape, head, armour, weapons. Draw a different weapon in the game and the figure changes.
- **All the art is original** and drawn by code.
- **Nearly all of the 3,142 monsters have an outline,** with a note on how sure we are of it. About 70% come from the monster's own card. The rest come from books, web searches or a best guess, and the guesses are marked so they can be fixed later.
- **Unknown stays unknown.** With no known shape, the page shows a lettered counter instead of a wrong picture.

The 3D table only plays back recorded fights for now. Playing on it is being built. An automatic check drives the real page in a real browser.

**Where to look:** [`web/`](../../web), [`table.js`](../../web/table.js) for the 3D table, [`api/`](../../src/combat_engine/api) for the server
