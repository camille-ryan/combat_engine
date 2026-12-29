/**
 * Drawing a board from one snapshot. No fetch, no clicks, no live session.
 *
 * Split out of `app.js` so a second page can draw the same board. `app.js` is all
 * module-level side effects -- it looks up its DOM and wires every listener at import
 * time -- so importing it from another page would wire the live encounter's handlers to
 * elements that are not there. Nothing in this file has a side effect at import.
 *
 * **The three overlay layers are found by id**, which is the contract with both pages:
 * `#board`, `#movement`, `#highlights`, same size, absolutely positioned, siblings inside
 * `.board-wrap`. `coords.place` writes identical offsets into all three, so a page that
 * nests them differently draws the board in the wrong place and nothing says so.
 *
 * `renderBoard` clears and redraws everything. Nothing here is incremental, which is the
 * rule in `web/CLAUDE.md` and the reason this is safe to call from a timeline scrubber.
 */

import {
  creatureCard,
  hideCard,
  moveCard,
  showCard,
  groundCard,
  thingCard,
  zoneCard,
} from "./card.js";
import { onBoard, boardPixelSize, place, squareRect, squaresOutline, squaresRect, standsStill } from "./coords.js";
import { clear, div } from "./dom.js";
import { floorColour } from "./land.js";
import { lineThing } from "./lines.js";

/**
 * The snapshot currently on screen, set by `renderBoard`.
 *
 * **Held so the hover cards read the frame being drawn.** In `app.js` the equivalent
 * lookup read the module-global `state`, which on the live page is the same object
 * `renderBoard` was handed -- but only by coincidence of call order. A replay scrubs
 * between frames, where "the snapshot being drawn" and "the newest snapshot" are
 * routinely different things, and a card built from the wrong one is a card describing a
 * creature's hit points two turns from now.
 */
let shown = null;

const layer = (id) => document.getElementById(id);
const key = (sq) => `${sq[0]},${sq[1]}`;

function setOf(squares) {
  return new Set((squares || []).map(key));
}

/** The doors as things on the board, so they have a card and can be pointed at. #2300. */
export function doorsOf(board) {
  return (board?.doors || []).map((d) => ({
    ...d, kind: "door", bars: d.kind === "portcullis", line: d.sides?.length > 0,
    label: `${d.shut ? "a shut" : d.kind === "portcullis" ? "a raised" : "an open"} ${d.what || d.kind || "door"}`,
  }));
}

/** The actors of the frame on screen, by wire id. */
export function actorsById() {
  return new Map((shown && shown.actors ? shown.actors : []).map((a) => [a.id, a]));
}

/** Wire ids as the names on screen. A rewrite, not a rule -- see `app.js`. */
const WIRE_ID = /\b(?:pc|npc)_\d+\b/g;

export function withNames(text) {
  if (!text) return text;
  const byId = actorsById();
  return String(text).replace(WIRE_ID, (id) => (byId.get(id) || {}).label || id);
}

export function isDown(actor) {
  return Boolean(actor.dead) || (actor.hp ?? 1) <= 0;
}

export function hpFraction(actor) {
  const max = actor.hp_max || 0;
  if (max <= 0) return 0;
  const hp = Math.max(0, Math.min(actor.hp ?? 0, max));
  return hp / max;
}

export function shortLabel(label) {
  // What stands in brackets is a second name, and no part of a short one.
  const bare = String(label).replace(/\s*\([^)]*\)/g, "").trim();
  const words = (bare || String(label).trim()).split(/\s+/);
  if (words.length === 1) return words[0].length > 8 ? words[0].slice(0, 6) : words[0];
  // Which one of several it is stays whole: 1, 11 and 12 are not one creature.
  const number = /^\d+$/.test(words.at(-1)) ? words.pop() : "";
  const first = words.map((w) => w[0]).join("").slice(0, number ? 3 : 4);
  return first.toUpperCase() + number;
}

/**
 * Attach the hover card to anything. `build` is called on entry rather than up front, so
 * a card is only assembled for the one thing being looked at.
 */
export function hovers(node, build) {
  node.addEventListener("mouseenter", (ev) => showCard(build(), ev));
  node.addEventListener("mousemove", moveCard);
  node.addEventListener("mouseleave", hideCard);
}

/** Light one square on an overlay layer. `data-sq` is how `stage.js` reads it back. */
export function tint(layerNode, classes, sq) {
  const h = div(classes);
  place(h, squareRect(sq[0], sq[1]));
  h.dataset.sq = key(sq);
  layerNode.appendChild(h);
}

/** Light where a trap can hit, while it is pointed at. A picked power's squares stay. */
export function showReach(thing) {
  for (const old of document.querySelectorAll("#highlights > .hl-reach")) old.remove();
  for (const sq of thing?.covers || []) tint(layer("highlights"), "hl hl-reach", sq);
}

/** The squares one way of moving reaches, in two tones. Risky first, because
 * `scripts/browser.py` clicks `.mv-free` and relies on the build order. */
function movementTones(movement, mode) {
  const m = movement || {};
  if (mode === "shift") {
    return [
      ["risky", []],
      ["free", m.shift || []],
    ];
  }
  if (mode === "jump" || mode === "climb") {
    const jumps = Object.values((mode === "jump" ? m.jumps : m.climbs) || {});
    return ["risky", "free"].map((tone) => [tone, jumps.filter((j) => j.risky === (tone === "risky")).map((j) => j.path.at(-1))]);
  }
  if (mode === "run") {
    const warned = m.warnings || {};
    const risky = [];
    const free = [];
    for (const sq of m.run || []) (warned[key(sq)] ? risky : free).push(sq);
    return [
      ["risky", risky],
      ["free", free],
    ];
  }
  return [
    ["risky", m.risky || []],
    ["free", m.free || []],
  ];
}

export function paintMovement(movement, mode) {
  const movementLayer = layer("movement");
  clear(movementLayer);
  for (const [tone, squares] of movementTones(movement, mode)) {
    for (const sq of squares) tint(movementLayer, `mv mv-${tone}`, sq);
  }
}

/** With a question open there is no movement range, so the same layer shows the squares
 * the answers are on instead. */
export function renderPendingSquares(pending) {
  if (!pending) return;
  const movementLayer = layer("movement");
  for (const sq of pending.about || []) tint(movementLayer, "mv mv-about", sq);
  for (const a of pending.answers || []) {
    for (const sq of a.squares || []) tint(movementLayer, "mv mv-answer", sq);
  }
}

/**
 * Everything on the board, from one snapshot.
 *
 * Terrain, then zones, then things, then tokens -- appended in that order so a creature
 * standing on something still wins the hover.
 *
 * Does **not** paint the movement range: that is the caller's business, because on the
 * live page it is drawn only while somebody has pressed Move, and a replay has nobody
 * pressing anything. Call `paintMovement` after this if you want it.
 */
export function renderBoard(s) {
  shown = s;
  const board = s.board || {};
  const width = board.width || 0;
  const height = board.height || 0;

  const boardLayer = layer("board");
  clear(boardLayer);
  clear(layer("movement"));
  clear(layer("highlights"));

  const size = boardPixelSize(width, height);
  for (const id of ["board", "movement", "highlights"]) {
    const node = layer(id);
    node.style.width = `${size.width}px`;
    node.style.height = `${size.height}px`;
  }

  const blocking = setOf(board.blocking);
  const difficult = setOf(board.difficult);
  const obscuring = setOf(board.obscuring);

  const does = new Map((board.ground || []).flatMap((g) => g.squares.map((sq) => [String(sq), g])));
  const under = new Map((board.floors || []).flatMap((f) => f.squares.map((sq) => [String(sq), floorColour(f.of)])));

  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const k = `${x},${y}`;
      const tile = div("tile");
      if (blocking.has(k)) tile.classList.add("t-blocking");
      if (difficult.has(k)) tile.classList.add("t-difficult");
      if (obscuring.has(k)) tile.classList.add("t-obscuring");
      if (under.get(k) && !blocking.has(k)) tile.style.backgroundColor = under.get(k);
      if (does.has(k)) hovers(tile, () => groundCard(does.get(k)));
      place(tile, squareRect(x, y));
      boardLayer.appendChild(tile);
    }
  }

  for (const { up, slope, squares } of board.heights || []) {
    const kind = `${up < 0 ? "down" : "up"}${slope ? " slope" : ""}`;
    for (const [x, y] of squares) {
      const step = div(`height ${kind}`, up ? `${up * 5} ft` : "");
      place(step, squareRect(x, y));
      boardLayer.appendChild(step);
    }
    // The thick side is where one goes up or down.
    for (const [x1, y1, x2, y2] of squaresOutline(squares)) {
      const a = squareRect(Math.min(x1, x2), Math.min(y1, y2));
      const rim = div(`rim ${kind}`);
      place(rim, x1 === x2 ? { left: a.left - 2, top: a.top, width: 4, height: a.height } : { left: a.left, top: a.top - 2, width: a.width, height: 4 });
      boardLayer.appendChild(rim);
    }
  }

  const hung = doorsOf(board).filter((d) => d.line);
  for (const edge of [...(board.edges || []), ...hung.flatMap((d) => d.sides.map((squares) => ({ squares, door: d })))]) {
    const line = div(`edge edge-${edge.door ? `door${edge.door.shut ? " shut" : ""}` : edge.kind}`);
    const [a, b] = edge.squares.map(([x, y]) => squareRect(x, y));
    const down = a.top === b.top;
    const thick = 6;
    place(line, down
      ? { left: Math.max(a.left, b.left) - thick / 2, top: a.top, width: thick, height: a.height }
      : { left: a.left, top: Math.max(a.top, b.top) - thick / 2, width: a.width, height: thick });
    hovers(line, () => thingCard(edge.door || lineThing(edge)));
    boardLayer.appendChild(line);
  }

  (board.zones || []).forEach((zone, i) => {
    // An aura near the edge reaches past it, and drew over the page beside the board.
    const squares = onBoard(zone.squares || [], board);
    for (const sq of squares) {
      const z = div(`zone zone-${i % 4}`);
      place(z, squareRect(sq[0], sq[1]));
      const owner = (actorsById().get(zone.owner) || {}).label || zone.owner;
      hovers(z, () => zoneCard(zone, owner));
      boardLayer.appendChild(z);
    }
    if (squares.length) {
      const tag = div("zone-label", zone.label || zone.id || "");
      const r = squaresRect(squares);
      tag.style.left = `${r.left}px`;
      tag.style.top = `${r.top}px`;
      boardLayer.appendChild(tag);
    }
  });

  // Traps last: one may lie under a plant, and is what a player has to see.
  const things = [...doorsOf(board).filter((d) => !d.line), ...(board.things || [])].sort((a, b) => (a.kind === "trap") - (b.kind === "trap"));
  for (const thing of things) {
    for (const sq of thing.squares || []) {
      const t = div(`thing thing-${thing.kind}${thing.over ? " over" : thing.sprung ? " sprung" : ""}${thing.shut ? " shut" : ""}`);
      place(t, squareRect(sq[0], sq[1]));
      t.dataset.thing = thing.id;
      hovers(t, () => thingCard(thing));
      t.addEventListener("mouseenter", () => showReach(thing));
      t.addEventListener("mouseleave", () => showReach(null));
      boardLayer.appendChild(t);
    }
  }

  for (const actor of s.actors || []) {
    const squares =
      actor.squares && actor.squares.length
        ? actor.squares
        : actor.square
          ? [actor.square]
          : [];
    if (!squares.length) continue;

    const down = isDown(actor);
    const token = div(`token side-${actor.side || "npc"}${actor.apart ? " apart" : ""}`);
    if (actor.is_current) token.classList.add("current");
    if (down) token.classList.add("dead");
    else if ((actor.conditions || []).includes("removed")) token.classList.add("gone");
    if (actor.bloodied && !down) token.classList.add("bloodied");
    place(token, squaresRect(squares));
    token.dataset.actor = actor.id;
    hovers(token, () => creatureCard(actor, withNames));

    token.appendChild(div("token-name", shortLabel(actor.label || actor.id)));
    const bar = div("token-hp");
    const fill = div("token-hp-fill");
    fill.style.width = `${hpFraction(actor) * 100}%`;
    bar.appendChild(fill);
    token.appendChild(bar);

    boardLayer.appendChild(token);
  }
}

/** The initiative strip. `s.actors` arrives already sorted by the server. */
export function renderOrder(s) {
  const orderLayer = layer("order");
  const boardLayer = layer("board");
  clear(orderLayer);
  for (const a of s.actors || []) {
    if (standsStill(a)) continue;
    const down = isDown(a);
    const chip = div(`unit side-${a.side || "npc"}${a.apart ? " apart" : ""}`);
    chip.dataset.actor = a.id;
    if (a.is_current) chip.classList.add("current");
    // A hero at 0 may still get up.
    if (down) chip.classList.add(a.side === "pc" && !a.dead ? "dying" : "dead");

    chip.appendChild(div("unit-face", shortLabel(a.label || a.id)));

    const bar = div("unit-hp");
    const fill = div("unit-hp-fill");
    if (a.bloodied) fill.classList.add("bloodied");
    if (down) fill.classList.add("gone");
    fill.style.width = `${hpFraction(a) * 100}%`;
    bar.appendChild(fill);
    chip.appendChild(bar);

    chip.appendChild(div("unit-name", a.calling || a.label || a.id));
    // One dot per effect *and* condition, added rather than `||` -- see `app.js`.
    const marks = (a.effects || []).length + (a.conditions || []).length;
    if (marks) {
      const dots = div("unit-dots");
      for (let i = 0; i < Math.min(marks, 4); i++) dots.appendChild(div("unit-dot"));
      chip.appendChild(dots);
    }

    chip.addEventListener("mouseenter", (ev) => {
      const token = boardLayer.querySelector(`.token[data-actor="${CSS.escape(a.id)}"]`);
      if (token) token.classList.add("peek");
      showCard(creatureCard(a, withNames), ev);
    });
    chip.addEventListener("mousemove", moveCard);
    chip.addEventListener("mouseleave", () => {
      for (const t of boardLayer.querySelectorAll(".token.peek")) t.classList.remove("peek");
      hideCard();
    });

    orderLayer.appendChild(chip);
  }
  // Whose turn it is stays in sight when there are too many to show.
  const now = orderLayer.querySelector(".current");
  if (now) {
    orderLayer.scrollLeft = now.offsetLeft - orderLayer.offsetLeft
      - (orderLayer.clientWidth - now.clientWidth) / 2;
  }
}
