// coords.js — the ONLY place engine (x, y) squares become positions.
//
// The engine board is flat: there is no vertical axis at all. #194 settled
// flight as three privileges on a flat board, so nothing in the engine carries
// a z. Any height the tabletop view shows is decoration.
//
// Two targets: screen pixels for the flat board, and world units for the
// tabletop in `table.js`, where one square is one unit on the ground (x, z).
//
// Consequence: no other module may do arithmetic on engine coordinates. If you
// need a new kind of geometry, add a function here.

/** Edge length of one board square, in CSS pixels. */
export const TILE = 46;

/**
 * Top-left screen position of engine square (x, y).
 * @returns {{px: number, py: number}}
 */
export function squareToScreen(x, y) {
  return { px: x * TILE, py: y * TILE };
}

/**
 * Inverse of squareToScreen: the engine square containing a screen position.
 * Coordinates are relative to the board's own origin.
 * @returns {{x: number, y: number}}
 */
export function screenToSquare(px, py) {
  return { x: Math.floor(px / TILE), y: Math.floor(py / TILE) };
}

/** Pixel size of a whole board that is `width` x `height` squares. */
export function boardPixelSize(width, height) {
  const { px, py } = squareToScreen(width, height);
  return { width: px, height: py };
}

/** CSS box for a single square. */
export function squareRect(x, y) {
  const { px, py } = squareToScreen(x, y);
  return { left: px, top: py, width: TILE, height: TILE };
}

/**
 * How far, in pixels, one engine square is from another.
 *
 * What a token has to travel to walk one step of its path. Here rather than in
 * the animator for the usual reason: it is a conversion from engine squares to
 * screen pixels, and an isometric renderer would answer it differently.
 */
export function squareDelta(from, to) {
  const a = squareToScreen(from[0], from[1]);
  const b = squareToScreen(to[0], to[1]);
  return { dx: b.px - a.px, dy: b.py - a.py };
}

/**
 * A vector `tiles` tiles long, pointing wherever (dx, dy) points.
 *
 * For the nudges: a creature leans half a tile toward what it is hitting, and
 * a creature that is hit rocks a quarter of a tile. The caller knows the
 * direction in raw screen pixels; only this module knows how big a tile is.
 *
 * A zero-length direction stays zero — two creatures on the same square have
 * no "toward", and normalising that would divide by nothing.
 */
export function tilesAlong(dx, dy, tiles) {
  const length = Math.hypot(dx, dy);
  if (!length) return { dx: 0, dy: 0 };
  const reach = TILE * tiles;
  return { dx: (dx / length) * reach, dy: (dy / length) * reach };
}

/**
 * CSS box covering every square in `squares` — a Large creature occupies 2x2,
 * so its token is the union of its four squares, not one of them.
 * @param {Array<[number, number]>} squares
 */
export function squaresRect(squares) {
  const boxes = (squares || []).map(([x, y]) => squareRect(x, y));
  if (boxes.length === 0) return { left: 0, top: 0, width: 0, height: 0 };
  const left = Math.min(...boxes.map((b) => b.left));
  const top = Math.min(...boxes.map((b) => b.top));
  const right = Math.max(...boxes.map((b) => b.left + b.width));
  const bottom = Math.max(...boxes.map((b) => b.top + b.height));
  return { left, top, width: right - left, height: bottom - top };
}

/** The engine square a pointer event landed on, given the board element. */
export function pointerSquare(boardEl, ev) {
  const r = boardEl.getBoundingClientRect();
  return screenToSquare(ev.clientX - r.left, ev.clientY - r.top);
}

/** Apply a rect from this module to an absolutely positioned element. */
export function place(el, rect) {
  el.style.left = `${rect.left}px`;
  el.style.top = `${rect.top}px`;
  el.style.width = `${rect.width}px`;
  el.style.height = `${rect.height}px`;
  return el;
}

// ------------------------------------------------------------ the tabletop

/** The middle of a creature's squares on the table, and how many wide it is. */
export function squaresToWorld(squares) {
  const xs = squares.map(([x]) => x);
  const ys = squares.map(([, y]) => y);
  const left = Math.min(...xs);
  const top = Math.min(...ys);
  const wide = Math.max(...xs) - left + 1;
  const deep = Math.max(...ys) - top + 1;
  return { x: left + wide / 2, z: top + deep / 2, span: Math.min(wide, deep) };
}

/** Where to write the name of some squares: their middle, if that is one of them and
 * nobody stands there, else the nearest with nobody beside it, or at least nobody on it. */
export function nameSpot(squares, taken) {
  const middle = squaresToWorld(squares);
  const own = new Set(squares.map(String));
  const held = new Set(taken.map(String));
  const under = [-0.1, 0.1].flatMap((dx) => [-0.1, 0.1].map((dz) => String(worldToSquare(middle.x + dx, middle.z + dz))));
  if (under.every((sq) => own.has(sq) && !held.has(sq))) return middle;
  const free = squares.filter((sq) => !held.has(String(sq)));
  const quiet = free.filter(([x, y]) => !taken.some(([a, b]) => Math.abs(a - x) < 2 && Math.abs(b - y) < 2));
  const best = [quiet, free, squares].find((some) => some.length);
  return squaresToWorld([nearestSquare(best, middle.x, middle.z)]);
}

/** A gate or a wall: it can be hit, but it is no creature and takes no turn. */
export function standsStill(actor) {
  return ["gate", "wall"].includes(actor.mini?.shape);
}

/** The squares that are on the board. An aura is sent whole, edge or no edge. */
export function onBoard(squares, { width, height }) {
  return squares.filter(([x, y]) => x >= 0 && y >= 0 && x < width && y < height);
}

/** The square a point on the table is in. */
export function worldToSquare(x, z) {
  return [Math.floor(x), Math.floor(z)];
}

/** Whichever of `squares` has its middle nearest a point on the table. */
export function nearestSquare(squares, x, z) {
  const far = ([sx, sy]) => Math.hypot(sx + 0.5 - x, sy + 0.5 - z);
  return squares.reduce((a, b) => (far(b) < far(a) ? b : a));
}

/** One step of a walk, in world units. */
export function worldDelta(from, to) {
  return { dx: to[0] - from[0], dz: to[1] - from[1] };
}

/** The outside edges of an area, as `[x1, z1, x2, z2]` in world units. */
export function squaresOutline(squares) {
  const inside = new Set(squares.map(([x, y]) => `${x},${y}`));
  const out = [];
  for (const [x, y] of squares) {
    if (!inside.has(`${x},${y - 1}`)) out.push([x, y, x + 1, y]);
    if (!inside.has(`${x},${y + 1}`)) out.push([x, y + 1, x + 1, y + 1]);
    if (!inside.has(`${x - 1},${y}`)) out.push([x, y, x, y + 1]);
    if (!inside.has(`${x + 1},${y}`)) out.push([x + 1, y, x + 1, y + 1]);
  }
  return out;
}
