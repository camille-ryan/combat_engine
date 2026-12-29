# UI

The page. Vanilla JS as ES modules, no build step, no framework, one
dependency. `app.js` (state, rendering), `card.js` (hover cards), `hero.js` (making a
hero), `gear.js` (what a hero wears), `restart.js` (the restart bar, everywhere), `feedback.js` (the feedback button, everywhere), `hands.js` (who plays whom), `spend.js` (may a hero use up what they carry), `asks.js` (when a power asks first), `skills.js` (who is best at what), `speak.js` (a bar for each hero in a talk), `map.js` (a town's map), `crew.js` (keeping a party). The 3D table: `table.js`,
`minis.js` (paper minis), `dice.js`, `counters.js` (conditions), `looks.js`, `props.js` (braziers, statues), `land.js` (rocks, brush, grass), `lines.js` (walls between squares), `heights.js` (ledges, stairs, pits), `bar.js`
(action bar, trays), `icons.js`, `stage.js` (swaps it in for the flat board).

Global rules are in the root `CLAUDE.md`.

## What holds this together

* **`lint.py` never looks at `web/`.** It is ruff over Python only, so the
  JavaScript here is unlinted. `node --check <file>` is the minimum before
  committing; it catches a syntax error and nothing else.
* **`scripts/browser.py` is the entire cover** — headless Chromium, clicks
  the real page, reads the DOM back. It is the only thing that can see a
  correct JSON payload the page ignores: an event stream under the wrong
  frame name and an animation keyed to a spelling nothing emitted were both
  invisible to every other check.
* **The DTO field names are a hand-maintained contract** with `api/dto.py`.
  No generated client, no schema. A rename is a two-component change and
  nothing will tell you if you miss a site.

## Rules

* **Pin the seed for any check that depends on the kit.** Drawn fresh,
  whether the acting creature carries an area power is a coin toss, and the
  check count moves between runs — **a count that moves hides a failure as
  easily as a skip**. `START_SEED`, `BLAST_SEED`, `AIMLESS_SEED` and
  `TRAP_SEED` exist for this.
* **Assert the absence, not just the presence.** A dead board and a board
  the server refused are indistinguishable in the DOM, so a check that a
  click does nothing must assert **no `/aim` or `/act` call was made**, not
  merely that no token moved.
* **Ask whether a control is enabled before clicking it.** Playwright
  retries a disabled button, then reports a timeout.
* **The server decides the rules; the page draws them.** Which squares a
  burst covers, what a blast catches, whether a creature may walk somewhere
  — all come over the wire. Do not reimplement a rule here, even a simple
  one.
* **Three overlay layers**, same size, absolutely positioned: `#board`
  (tiles, zones, things, tokens), `#movement` (range, pending answers),
  `#highlights` (aim, hit, path, origin). Append into `#board` between the
  zone loop and the token loop so a creature standing on something still
  wins the hover. `renderBoard` clears and redraws everything each render —
  nothing here is incremental.
* **`browser.py` asserts on class names**, so renaming a CSS class is a
  two-file change. Adding nodes is safe.
* **The flat board stays the authority, hidden, while the 3D table shows.**
  `stage.js` copies its lit squares over and hands back a square. Light one
  with `board.tint`, and put what a click means in `app.js`'s `pick`, never
  in `table.js`.
* **A skip in `browser.py` that names a missing power or square is a stale
  seed.** Pick another; it is not a pass.
* **Three.js is the only dependency**, vendored in `vendor/three/`. Its code
  is never edited; `leaks.py` may need a comment reworded. Import it from
  `table.js` alone, and load `table.js` with `import()`, so the flat board
  never downloads it.
* **Mini art is original**, never traced or copied from a book.
* **`minis.js` draws what `actor.mini` says and guesses nothing about gear.**
  A shape word in `api/mini_shapes.tsv` needs a drawing in `DRAW`; one
  without is a lettered counter.
* **Nothing a hero may take is left off `hero.js`'s page**, only greyed.
* **A grey bar icon is `aria-disabled`, never `disabled`**, or its hover dies.
  Its reason is the server's, and only `in_fight: false` takes one off the bar.

## Seam

`web/` reaches `api/` over HTTP and nothing else. It imports no Python and
no Python imports it. The endpoint paths are hardcoded in `app.js`, as
template literals — for the list, from the repo root:

```
grep -oE '/api/[a-zA-Z/{}$.]+' web/app.js | sort -u
```

The settings panel keeps two things in `localStorage` that change behaviour
enough to matter when reproducing a bug: `dnd4e.freeform` (clicking the
board to target, off by default) and `dnd4e.speed`.
