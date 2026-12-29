/** The land of a map: what is underfoot, and what grows or lies on it. #2297.
 *
 * The words are the map's own and anybody may write another, so each is matched by what is in
 * it. `table.js` hands Three over, so that it stays the only file that loads it. All drawn here.
 */

/** Underfoot: hue, saturation and light, and how much it varies. */
const FLOORS = [
  [/grass|meadow|field/, { tone: [88, 30, 40], blades: "hsla(95, 34%, 26%, .5)" }],
  [/road|path|track|dirt|earth/, { tone: [37, 24, 47], specks: "hsla(38, 18%, 74%, .6)" }],
  [/sand/, { tone: [44, 42, 66], specks: "hsla(40, 30%, 50%, .4)" }],
  [/wood|plank/, { tone: [28, 34, 42] }],
  [/ice|snow/, { tone: [200, 30, 84] }],
  [/water|river|pool/, { tone: [203, 46, 44] }],
  [/mud|swamp|marsh/, { tone: [34, 26, 30], blades: "hsla(80, 22%, 26%, .4)" }],
  [/stone|flag|cobble/, { tone: [36, 6, 56], specks: "hsla(36, 6%, 40%, .4)" }],
];

/** What lies flat and is no floor: its colour, for a word found in it. The last is any other. */
const LIES = [
  [/blood|\bred\b/, "#8e2a22"], [/green|slime/, "#3f8a4a"], [/blue/, "#3b6fa8"], [/yellow|orange|treasure|coin|gold/, "#d0a03c"],
  [/circle|rune|runic|portal|purple|magic|binding/, "#7a55b0"], [/bone|skull|straw/, "#cdbd92"],
  [/rope|cart|scaffold|balcony|lift/, "#7d5c38"], [/roots|plant|growth/, "#4f6b34"], [/./, "#7a6038"],
];
const liesAs = (word) => LIES.find(([like]) => like.test(word));
const tinted = (word) => liesAs(word) !== LIES.at(-1);

const floorOf = (word) => FLOORS.find(([like]) => like.test(word))?.[1];

/** Whether a patch of it is painted on the mat, as mud and water are. */
export const isFloor = (word) => Boolean(floorOf(word.toLowerCase())) && !tinted(word.toLowerCase()) && !drawingOf(word.toLowerCase(), {}).known;

/** For the flat board: a plain colour, or nothing for a word nobody knows. */
export function floorColour(word) {
  const look = floorOf(word.toLowerCase());
  return look ? `hsl(${look.tone[0]} ${look.tone[1]}% ${look.tone[2] - 18}%)` : "";
}

/**
 * Paint the floors of a map, `px` to a square. The first covers the most ground and lies
 * under the others, whose edges are soft: a road is no row of tiles. `over` are floors
 * already painted: what lies on one is blotches on it, unless it is water.
 */
export function paintFloors(c, floors, px, roll, over = null) {
  const under = new Set((over || []).filter((f) => floorOf(f.of.toLowerCase())).flatMap((f) => f.squares.map(String)));
  const known = floors.map((f) => ({ ...f, look: floorOf(f.of.toLowerCase()) })).filter((f) => f.look)
    .sort((a, b) => b.squares.length - a.squares.length);
  known.forEach(({ look, squares, of }, n) => {
    const thin = (sq) => under.has(String(sq)) && !/water|river|pool/.test(of.toLowerCase());
    const [hue, sat, light] = look.tone;
    for (const [x, y] of squares.filter((sq) => !thin(sq))) {
      const at = [(x + 0.5) * px, (y + 0.5) * px];
      const shade = (a) => `hsla(${hue}, ${sat}%, ${light}%, ${a})`;
      if (n === 0 && !over) {
        c.fillStyle = shade(1);
        c.fillRect(x * px, y * px, px, px);
        continue;
      }
      const round = c.createRadialGradient(...at, 0, ...at, px * 0.98);
      round.addColorStop(0, shade(1));
      round.addColorStop(0.62, shade(1));
      round.addColorStop(1, shade(0));
      c.fillStyle = round;
      c.fillRect(at[0] - px, at[1] - px, px * 2, px * 2);
    }
    for (const [x, y] of squares) {
      for (let i = 0; i < 5; i++) {
        const [a, b, r] = [(x + roll()) * px, (y + roll()) * px, px * (0.2 + roll() * 0.4)];
        const blot = c.createRadialGradient(a, b, 0, a, b, r);
        const tint = `${hue + (roll() - 0.5) * 16}, ${sat}%, ${light + (roll() - 0.5) * 18}%`;
        blot.addColorStop(0, `hsla(${tint}, .5)`);
        blot.addColorStop(1, `hsla(${tint}, 0)`);
        c.fillStyle = blot;
        c.fillRect(a - r, b - r, r * 2, r * 2);
      }
      for (let i = 0; i < 26 && look.blades; i++) {
        const [a, b] = [(x + roll()) * px, (y + roll()) * px];
        c.strokeStyle = look.blades;
        c.lineWidth = 1.5;
        c.beginPath();
        c.moveTo(a, b);
        c.lineTo(a + (roll() - 0.5) * px * 0.07, b - px * (0.05 + roll() * 0.08));
        c.stroke();
      }
      for (let i = 0; i < 12 && look.specks && !thin([x, y]); i++) {
        c.fillStyle = look.specks;
        c.beginPath();
        c.arc((x + roll()) * px, (y + roll()) * px, px * (0.012 + roll() * 0.025), 0, 7);
        c.fill();
      }
    }
  });
  return known.length > 0;
}

/** Any word at all. */
const ANY = /./;

/** Stairs, and the ways the map has a word for. */
const STAIRS = /\bstairs?\b|staircase|\bsteps\b|ladder/;
const UP = { north: [0, -1], south: [0, 1], west: [-1, 0], east: [1, 0] };

/**
 * The way a whole staircase climbs, as an [x, y] step; nothing for what is no stairs. The map's
 * own word `up` counts first. Without one: between walls on both sides, never into one, and
 * where no walls say, the short way over, as wide steps go. #2536.
 */
export function climbOf(word, squares, solid, up = "") {
  if (!STAIRS.test(word.toLowerCase())) return null;
  // "north or south" is the line alone: either end will do.
  const told = UP[up.split(" ")[0]];
  if (told) return told;
  const mine = new Set(squares.map(String));
  const shut = ([a, b]) => {
    const next = squares.map(([x, y]) => `${x + a},${y + b}`).filter((sq) => !mine.has(sq));
    return next.filter((sq) => solid.has(sq)).length / next.length;
  };
  const { north, south, west, east } = UP;
  const [tall, wide] = [Math.min(shut(west), shut(east)), Math.min(shut(north), shut(south))];
  const long = (n) => new Set(squares.map((sq) => sq[n])).size;
  const alone = squares.length === 1 && Object.values(UP).find((way) => shut(way));
  if (tall === wide && alone) return alone;
  const upright = tall === wide ? long(1) <= long(0) : tall > wide;
  const [one, other] = upright ? [north, south] : [east, west];
  return shut(other) > shut(one) ? other : one;
}

/** The middle and the size of one square's part of a thing that runs on into the next. */
function part(beside, edge) {
  const to = (a, b) => (beside.some(([x, y]) => x === a && y === b) ? 0.5 : edge);
  const [e, w, s, n] = [to(1, 0), to(-1, 0), to(0, 1), to(0, -1)];
  return { x: (e - w) / 2, z: (s - n) / 2, wide: e + w, deep: s + n };
}

/** Which way its back is: to a wall, or else away from the rest of it. */
const backOf = (beside, walls) => walls[0] || (beside[0] ? [-beside[0][0], -beside[0][1]] : [0, -1]);

/** What lies or grows there: how high it is, and how to build one square of it. `solid` ones only where nobody walks. */
const GROWS = [
  [/debris|rubble|wreckage|uneven|^stones?$/, { high: 0.12, build(k, roll) {
    for (let i = 0; i < 9; i++) {
      const r = 0.05 + roll() * 0.08;
      k.rock(r, `hsl(34, 12%, ${38 + roll() * 20}%)`, [spread(roll, 0.8), r * 0.5, spread(roll, 0.8)]);
    }
  } }],
  // One ring round all of its squares, drawn with the first of them. Nothing stands up from it.
  [/(?<!stone )\bcircles?\b/, { high: 0.03, build(k, roll, beside, walls, word, climb, { first, x, z, wide, deep }) {
    const colour = liesAs(word)[1];
    k.wash(colour, 0.16);
    if (!first) return;
    for (const [out, thick] of [[0.96, 0.05], [0.8, 0.028]]) k.ring(out, thick, colour, [x, 0.02, z], [wide / 2, deep / 2]);
    const spot = (i, far) => [x + Math.sin((i * Math.PI) / 3) * far * (wide / 2), z - Math.cos((i * Math.PI) / 3) * far * (deep / 2)];
    // Two triangles inside it, and a sign between the rings at each of their points.
    for (let i = 0; i < 6; i++) {
      const [[ax, az], [bx, bz]] = [spot(i, 0.8), spot(i + 2, 0.8)];
      k.glow([Math.hypot(bx - ax, bz - az), 0.008, 0.03], colour, [(ax + bx) / 2, 0.018, (az + bz) / 2], [0, -Math.atan2(bz - az, bx - ax), 0]);
      const [sx, sz] = spot(i + 0.5, 0.88);
      k.glow([0.09, 0.012, 0.09], colour, [sx, 0.022, sz], [0, roll() * 3, 0]);
    }
  } }],
  [/ladder/, { high: 0.85, low: true, build(k, roll, beside, walls, word, { way: [a, b] }) {
    // One ladder, however wide its place is.
    if (beside.some(([x, y]) => x + y < 0)) return;
    const side = (s) => [b ? s : 0, a ? s : 0];
    const leans = walls.some(([x, y]) => x === a && y === b);
    if (!leans) k.box([0.8, 0.012, 0.8], "#16110f", [0, 0.006, 0]);
    // Against its wall, or else flat over the hole it goes down.
    const at = (up) => (leans ? [a * (0.22 + 0.26 * up), 0.92 * up, b * (0.22 + 0.26 * up)] : [a * (up - 0.5) * 0.8, 0.03, b * (up - 0.5) * 0.8]);
    const tilt = leans ? Math.atan2(0.26, 0.92) : Math.PI / 2;
    for (const s of [-0.2, 0.2]) {
      const [[x, y, z], [i, j]] = [at(0.5), side(s)];
      k.box([0.06, leans ? 0.98 : 0.86, 0.06], "#7d5c38", [x + i, y, z + j], [b * tilt, 0, -a * tilt]);
    }
    for (const up of [0.12, 0.31, 0.5, 0.69, 0.88]) k.box(b ? [0.4, 0.04, 0.04] : [0.04, 0.04, 0.4], "#9a7446", at(up));
  } }],
  [/\b(broken|smashed|fallen|splintered)\b.*\bdoor/, { high: 0.1, build(k, roll) {
    // Its boards on the floor, two of them snapped.
    for (let i = 0; i < 6; i++) {
      const long = i % 3 === 1 ? 0.34 : 0.62 + roll() * 0.2;
      k.box([0.13, 0.035, long], `hsl(26, 38%, ${25 + roll() * 9}%)`, [(i - 2.5) * 0.14, 0.025 + (i % 2) * 0.02, spread(roll, 0.2)], [spread(roll, 0.06), spread(roll, 0.7), 0]);
    }
    k.box([0.6, 0.03, 0.06], "#4a4744", [0.04, 0.08, -0.12], [0, 0.5, 0]);
  } }],
  [/basin|fountain|\bwells?\b(?! house)/, { high: 0.42, low: true, build(k) {
    k.cone(0.4, 0.26, 0.36, "#a39c8e", [0, 0.18, 0]);
    k.ring(0.4, 0.09, "#c2bbab", [0, 0.37, 0], [1, 1], false);
    k.rod(0.33, 0.012, "#3f86b5", [0, 0.366, 0]);
  } }],
  [STAIRS, { high: 0.06, build(k, roll, beside, walls, word, { way: [a, b], at, of, said }) {
    // Treads across the way up, almost flat: whoever stands there stands on the floor. They
    // get lighter to the top of the whole staircase, where the map says which end that is.
    for (let i = 0; i < 4; i++) {
      const [off, tall] = [-0.375 + i * 0.25, said ? 0.015 + i * 0.012 : 0.03];
      const light = said ? 40 + (42 * (at * 4 + i)) / (of * 4 - 1) : 50 + (i % 2) * 16;
      k.box(a ? [0.23, tall, 0.96] : [0.96, tall, 0.23], `hsl(36, 9%, ${light}%)`, [a * off, tall / 2, b * off]);
    }
  } }],
  [/\b(pit|hole|chasm|oubliette|drop|abyss)\b(?! (slope|bottom))/, { high: 0.03, build(k, roll, beside) {
    k.box([1, 0.012, 1], "#16110f", [0, 0.006, 0]);
    k.rim("#6f6455", beside);
  } }],
  [/\b(table|desk|counter)s?\b/, { high: 0.42, low: true, build(k, roll, beside) {
    const { x, z, wide, deep } = part(beside, 0.4);
    k.box([wide, 0.06, deep], "#8a6238", [x, 0.39, z]);
    for (const a of [-1, 1]) for (const b of [-1, 1]) k.box([0.07, 0.36, 0.07], "#5d4228", [a * 0.32, 0.18, b * 0.32]);
  } }],
  [/\b(chair|stool|bench|throne)s?\b/, { high: 0.55, low: true, build(k, roll, beside, walls, word) {
    const run = /bench/.test(word);
    const { x, z, wide, deep } = run ? part(beside, 0.42) : { x: 0, z: 0, wide: 0.42, deep: 0.42 };
    k.box([wide, 0.05, run && wide >= deep ? 0.34 : deep], "#8a6238", [x, 0.25, z]);
    for (const a of [-1, 1]) for (const b of [-1, 1]) k.box([0.05, 0.24, 0.05], "#5d4228", [a * 0.16, 0.12, b * 0.14]);
    if (!/chair|throne/.test(word)) return;
    const [a, b] = backOf(beside, walls);
    k.box([a ? 0.05 : 0.42, 0.32, b ? 0.05 : 0.42], "#6f4d2c", [a * 0.19, 0.42, b * 0.19]);
  } }],
  [/\b(bed|cot|bunk)s?\b/, { high: 0.3, low: true, build(k, roll, beside, walls) {
    const { x, z, wide, deep } = part(beside, 0.42);
    k.box([wide, 0.16, deep], "#6a4a2c", [x, 0.08, z]);
    k.box([wide - 0.06, 0.08, deep - 0.06], "#8c4038", [x, 0.2, z]);
    // One head to a bed, however many squares it is.
    const [a, b] = beside.length ? (beside.some(([, j]) => j) ? [0, -1] : [-1, 0]) : backOf(beside, walls);
    if (beside.some(([i, j]) => i === a && j === b)) return;
    k.box([a ? 0.2 : 0.56, 0.07, b ? 0.2 : 0.56], "#e6dfcb", [a * 0.28, 0.26, b * 0.28]);
  } }],
  [/\baltars?\b/, { high: 0.55, low: true, build(k, roll, beside) {
    const [base, top] = [part(beside, 0.36), part(beside, 0.44)];
    k.box([base.wide, 0.44, base.deep], "#a39c8e", [base.x, 0.22, base.z]);
    k.box([top.wide, 0.09, top.deep], "#c2bbab", [top.x, 0.48, top.z]);
    k.box([0.3, 0.012, top.deep], "#7e2f35", [0, 0.53, top.z]);
  } }],
  [/\bchests?\b/, { high: 0.42, low: true, build(k) {
    k.box([0.6, 0.26, 0.4], "#7d5430", [0, 0.13, 0]);
    k.box([0.64, 0.12, 0.44], "#916338", [0, 0.32, 0]);
    for (const x of [-0.2, 0.2]) k.box([0.06, 0.4, 0.46], "#4a4744", [x, 0.2, 0]);
    k.box([0.1, 0.12, 0.04], "#d0a03c", [0, 0.25, 0.23]);
  } }],
  [/coffin|sarcophagus/, { high: 0.45, low: true, build(k, roll, beside) {
    const { x, z, wide, deep } = part(beside, 0.4);
    k.box([wide, 0.34, deep], "#938c7e", [x, 0.17, z]);
    k.box([wide + 0.06, 0.08, deep + 0.06], "#b3ac9d", [x, 0.38, z]);
  } }],
  [/^(?!top of).*(shelf|shelves|bookcase|cabinet)/, { high: 1.05, low: true, build(k, roll, beside, walls) {
    const { x, z, wide, deep } = part(beside, 0.44);
    const along = wide >= deep;
    k.box(along ? [wide, 1.05, 0.34] : [0.34, 1.05, deep], "#5d4228", [x, 0.525, z]);
    for (const y of [0.22, 0.52, 0.82]) {
      for (let i = 0; i < 6; i++) {
        const [off, tall] = [-0.35 + i * 0.14, 0.17 + roll() * 0.06];
        const dye = `hsl(${[8, 34, 110, 210][Math.floor(roll() * 4)]}, 34%, ${32 + roll() * 18}%)`;
        k.box(along ? [0.11, tall, 0.4] : [0.4, tall, 0.11], dye, along ? [off, y, 0] : [0, y, off]);
      }
    }
  } }],
  [/boulder|rock/, { high: 0.95, build(k, roll) {
    k.rock(0.44 + roll() * 0.12, stone(roll), [spread(roll, 0.12), 0.34, spread(roll, 0.12)]);
    for (let i = 0; i < 3; i++) {
      const [a, r] = [roll() * 6.3, 0.12 + roll() * 0.12];
      k.rock(r, stone(roll), [Math.cos(a) * 0.36, r * 0.6, Math.sin(a) * 0.36]);
    }
  } }],
  // The page may call it fifty feet. As high as that it would hide the fight.
  [/cliff|outcrop|crag/, { high: 1.8, build(k, roll) {
    // Leaning blocks that run into one another, so that several squares are one crag.
    const tone = () => `hsl(${34 + roll() * 8}, ${14 + roll() * 8}%, ${36 + roll() * 14}%)`;
    const top = 1.1 + roll() * 0.6;
    k.crag(0.5, 0.74, top, tone(), [spread(roll, 0.1), top / 2, spread(roll, 0.1)]);
    for (let i = 0; i < 3; i++) {
      const [a, tall] = [roll() * 6.3, 0.35 + roll() * 0.75];
      k.crag(0.16, 0.34, tall, tone(), [Math.cos(a) * 0.3, tall / 2, Math.sin(a) * 0.3]);
    }
  } }],
  [/brush|bush|foliage|undergrowth|thicket|hedge|plants|branches/, { high: 0.5, low: true, build(k, roll) {
    for (let i = 0; i < 8; i++) {
      const r = 0.2 + roll() * 0.13;
      const [x, z] = [((i % 3) - 1) * 0.32, (Math.floor(i / 3) - 1) * 0.32];
      k.leaf(r, `hsl(${106 + roll() * 20}, ${36 + roll() * 12}%, ${20 + roll() * 12}%)`, [x + spread(roll, 0.2), r * 0.6, z + spread(roll, 0.2)]);
    }
  } }],
  [/grave|tomb|headstone/, { high: 0.6, build(k, roll) {
    k.box([0.5, 0.4, 0.13], "#a09a8c", [0, 0.2, -0.36], [0, 0, spread(roll, 0.12)]);
    k.rod(0.25, 0.13, "#a09a8c", [0, 0.4, -0.36], [Math.PI / 2, 0, 0]);
    k.box([0.5, 0.05, 0.66], "#8a7448", [0, 0.025, 0.07]);
  } }],
  [/tree|oak|pine/, { high: 1.7, build(k, roll) {
    k.rod(0.09, 0.8, "#6a4a2c", [0, 0.4, 0]);
    for (const [r, x, y, z] of [[0.44, 0, 1.15, 0], [0.3, 0.26, 0.95, 0.1], [0.3, -0.22, 1, -0.14]]) {
      k.leaf(r, `hsl(${100 + roll() * 20}, 36%, ${26 + roll() * 9}%)`, [x, y, z]);
    }
  } }],
  [/pillar|column|monolith|\bposts?\b|standing stone/, { high: 1.35, build(k, roll) {
    const tone = pale(roll);
    k.box([0.74, 0.12, 0.74], tone, [0, 0.06, 0]);
    k.rod(0.27, 1.12, tone, [0, 0.66, 0]);
    for (const y of [0.17, 1.17]) k.rod(0.32, 0.09, tone, [0, y, 0]);
    k.box([0.7, 0.12, 0.7], tone, [0, 1.28, 0]);
  } }],
  [/statue/, { high: 1.3, build(k, roll) {
    // Somebody in a long cloak, with both hands on a sword that stands before them.
    const [tone, turn] = [pale(roll), Math.floor(roll() * 4) * (Math.PI / 2)];
    const at = (x, y, z) => [x * Math.cos(turn) + z * Math.sin(turn), y, z * Math.cos(turn) - x * Math.sin(turn)];
    const part = (size, x, y, z) => k.box(size, tone, at(x, y, z), [0, turn, 0]);
    k.box([0.74, 0.22, 0.74], tone, [0, 0.11, 0]);
    k.cone(0.15, 0.25, 0.68, tone, at(0, 0.56, -0.02));
    part([0.44, 0.15, 0.2], 0, 0.9, -0.02);
    for (const side of [-1, 1]) part([0.09, 0.28, 0.12], side * 0.2, 0.76, 0.08);
    k.leaf(0.12, tone, at(0, 1.1, -0.02));
    part([0.05, 0.52, 0.03], 0, 0.5, 0.25);
    part([0.22, 0.04, 0.05], 0, 0.7, 0.25);
  } }],
  [/low wall|parapet|fence/, { high: 0.45, low: true, build(k, roll, beside) {
    // From the middle to each side it goes on at, so that a row of them is one wall.
    const runs = beside.length ? beside : [[1, 0], [-1, 0]];
    const row = (y, tall, wide) => {
      for (const [a, b] of runs) {
        for (const from of [0, 0.25]) {
          const size = [a ? 0.25 : wide, tall, b ? 0.25 : wide];
          k.box(size, pale(roll), [a * (from + 0.125), y, b * (from + 0.125)], [0, spread(roll, 0.08), 0]);
        }
      }
    };
    row(0.1, 0.2, 0.36);
    row(0.28, 0.17, 0.32);
    k.box([0.36, 0.42, 0.36], pale(roll), [0, 0.21, 0]);
  } }],
  [/crate|box|barrel/, { high: 0.62, low: true, build(k, roll) {
    const crate = (r, x, y, z) => {
      const [turn, plank] = [[0, spread(roll, 0.7), 0], `hsl(${30 + roll() * 6}, 36%, ${40 + roll() * 9}%)`];
      k.box([r, r, r], plank, [x, y + r / 2, z], turn);
      for (const up of [0.07, 0.93]) k.box([r * 1.06, r * 0.13, r * 1.06], "#5d4228", [x, y + r * up, z], turn);
    };
    crate(0.38, -0.2, 0, -0.16);
    crate(0.34, 0.22, 0, -0.12);
    crate(0.3, -0.04, 0, 0.26);
    crate(0.26, -0.14, 0.4, -0.12);
  } }],
  // Anybody walks through it and nobody sees past it. #2308.
  [/curtain|tapestr|drape|hanging|cloth/, { high: 1.25, low: true, build(k, roll, beside, walls) {
    // It hangs along its own row, and on to the wall at each end.
    const along = beside[0] || walls[0] || [1, 0];
    const ends = [along, [-along[0], -along[1]]];
    const has = (all, [a, b]) => all.some(([x, y]) => x === a && y === b);
    const runs = [...beside, ...ends.filter((way) => !has(beside, way) && has(walls, way))];
    const dye = (light) => `hsl(${350 + roll() * 6}, 46%, ${light + roll() * 4}%)`;
    for (const [a, b] of runs.length > 1 ? runs : ends) {
      for (let i = 0; i < 4; i++) {
        const [out, off] = [0.0625 + i * 0.125, i % 2 ? 0.035 : -0.035];
        const at = (y) => [a * out + (b ? off : 0), y, b * out + (a ? off : 0)];
        k.box([a ? 0.13 : 0.07, 1.12, b ? 0.13 : 0.07], dye(i % 2 ? 27 : 33), at(0.58));
        k.box([a ? 0.13 : 0.08, 0.05, b ? 0.13 : 0.08], "#c9a14a", at(0.1));
      }
      k.box([a ? 0.5 : 0.05, 0.05, b ? 0.5 : 0.05], "#5d4228", [a * 0.25, 1.17, b * 0.25]);
    }
  } }],
  [/\bhay\b|\bbales?\b/, { high: 0.5, low: true, build(k, roll) {
    const bale = (x, y, z, turn) => {
      k.box([0.62, 0.26, 0.36], `hsl(${44 + roll() * 6}, 52%, ${52 + roll() * 8}%)`, [x, y, z], [0, turn, 0]);
      for (const off of [-0.17, 0.17]) k.box([0.03, 0.27, 0.37], "#8a6a2e", [x + off * Math.cos(turn), y, z - off * Math.sin(turn)], [0, turn, 0]);
    };
    bale(-0.02, 0.13, -0.2, spread(roll, 0.2));
    bale(0.02, 0.13, 0.22, spread(roll, 0.2));
    bale(0, 0.39, 0, spread(roll, 0.6));
  } }],
  [/woodpile|stacked wood|\blogs?\b|firewood/, { high: 0.4, low: true, build(k, roll) {
    for (const [z, y] of [[-0.24, 0.09], [0, 0.09], [0.24, 0.09], [-0.12, 0.25], [0.12, 0.25]]) {
      k.rod(0.1, 0.78, `hsl(${26 + roll() * 6}, 36%, ${28 + roll() * 10}%)`, [spread(roll, 0.06), y, z], [0, 0, Math.PI / 2]);
    }
  } }],
  [/stump/, { high: 0.3, low: true, build(k) {
    k.cone(0.24, 0.32, 0.28, "#5f4229", [0, 0.14, 0]);
    k.rod(0.21, 0.02, "#b48d5c", [0, 0.29, 0]);
  } }],
  [/anvil/, { high: 0.5, low: true, build(k) {
    k.rod(0.2, 0.24, "#6a4a2c", [0, 0.12, 0]);
    k.box([0.18, 0.1, 0.16], "#4a4d52", [0, 0.29, 0]);
    k.box([0.5, 0.12, 0.2], "#5c6066", [0, 0.4, 0]);
  } }],
  [/cauldron|kettle/, { high: 0.55, low: true, build(k) {
    k.cone(0.36, 0.24, 0.4, "#34363a", [0, 0.28, 0]);
    k.rod(0.39, 0.05, "#4a4d52", [0, 0.49, 0]);
    k.rod(0.32, 0.02, "#5d8a3c", [0, 0.51, 0]);
  } }],
  [/troph/, { high: 0.95, low: true, build(k, roll) {
    // Two poles with a hide between them, and a horned skull on top.
    for (const x of [-0.3, 0.3]) k.rod(0.03, 0.9, "#5d4228", [x, 0.45, 0]);
    k.box([0.66, 0.05, 0.05], "#5d4228", [0, 0.84, 0]);
    k.box([0.5, 0.44, 0.03], `hsl(${24 + roll() * 10}, 34%, 40%)`, [0, 0.58, 0]);
    k.box([0.15, 0.17, 0.12], "#e3d9bd", [0, 0.92, 0.03]);
    for (const x of [-1, 1]) k.cone(0.01, 0.035, 0.2, "#cdbd92", [x * 0.12, 1.03, 0.03]);
  } }],
  [/wall|house|building|tower|\bhut\b|battlement/, { high: 0.92, solid: true, build(k, roll, beside, walls, word) {
    k.wall([0.98, 0.8, 0.98], [0, 0.4, 0]);
    k.box([1.04, 0.12, 1.04], /house|building|\bhut$/.test(word) ? "#8a4a36" : "#9b9382", [0, 0.86, 0]);
  } }],
  // Whatever word a map has that is none of these: a block, with its name on its card.
  [ANY, { high: 0.6, build: (k) => k.box([0.8, 0.6, 0.8], "#8a7a62", [0, 0.3, 0]) }],
];

/** A patch nobody drew that one walks over: a wash of colour with a rim, and nothing standing. */
const FLAT = { high: 0.02, build(k, roll, beside, walls, word) {
  const colour = liesAs(word)[1];
  k.wash(colour, isFloor(word) ? 0 : 0.5);
  if (!isFloor(word)) k.rim(colour, beside);
} };

/** The drawing for a word, and whether it is one of its own. */
function drawingOf(word, { flat = false, shut = false }) {
  const [like, look] = GROWS.find(([like, { solid }]) => like.test(word) && (shut || !solid));
  return { look: like === ANY && flat ? FLAT : look, known: like !== ANY };
}

const spread = (roll, wide) => (roll() - 0.5) * wide;
const pale = (roll) => `hsl(${36 + roll() * 8}, 7%, ${54 + roll() * 10}%)`;
const stone = (roll) => `hsl(${210 + roll() * 20}, 5%, ${50 + roll() * 16}%)`;

/**
 * One square of it. `low` in what comes back says it is pressed down where somebody
 * stands, for a mini in the brush has to be seen. `beside` are the ways, as [x, y] steps,
 * to the squares next to it with the same on them, and `walls` to those with a wall.
 * `climb` is for stairs: the `way` up, and which row this is `at` `of` them all.
 * `whole` is the middle of all its squares, seen from this one, how big they are together,
 * and whether this is the `first` of them.
 * `flat` is the server's word that one walks over it and gets no cover; `shut` that nobody does.
 */
export function makeLand(THREE, word, roll, { beside = [], walls = [], flat = false, shut = false, brick = null, whole = { first: true, x: 0, z: 0, wide: 1, deep: 1 }, climb = { way: [0, -1], at: 0, of: 1, said: false } } = {}) {
  const said = word.toLowerCase();
  const { look, known } = drawingOf(said, { flat, shut });
  const { high, low, build } = look;
  const model = new THREE.Group();
  const put = (shape, color, at, turn) => {
    const mesh = new THREE.Mesh(shape, new THREE.MeshStandardMaterial({ color, roughness: 0.92, flatShading: true }));
    mesh.position.set(...at);
    if (turn) mesh.rotation.set(...turn);
    mesh.castShadow = mesh.receiveShadow = true;
    model.add(mesh);
    return mesh;
  };
  const wash = (colour, opacity) => {
    const mesh = put(new THREE.BoxGeometry(1, 0.012, 1), colour, [0, 0.006, 0]);
    Object.assign(mesh.material, { transparent: true, opacity, depthWrite: false });
    mesh.castShadow = false;
  };
  const rim = (colour, same) => {
    for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      if (same.some(([x, y]) => x === a && y === b)) continue;
      put(new THREE.BoxGeometry(a ? 0.05 : 1, 0.02, b ? 0.05 : 1), colour, [a * 0.475, 0.012, b * 0.475]).castShadow = false;
    }
  };
  /** A flat ring: how far out it reaches, how thick it is, and the two halves of its size. */
  const ring = (out, thick, colour, at, [a, b], lit = true) => {
    const mesh = put(new THREE.RingGeometry(out - thick, out, 48), colour, at, [-Math.PI / 2, 0, 0]);
    mesh.scale.set(a, b, 1);
    if (lit) glowing(mesh, colour);
  };
  const glowing = (mesh, colour) => {
    mesh.castShadow = false;
    Object.assign(mesh.material, { emissive: new THREE.Color(colour), emissiveIntensity: 0.9 });
  };
  build({
    wash,
    ring,
    glow: (size, colour, at, turn) => glowing(put(new THREE.BoxGeometry(...size), colour, at, turn), colour),
    rim,
    wall: (size, at) => { Object.assign(put(new THREE.BoxGeometry(...size), "#ffffff", at).material, { map: brick, flatShading: false }); },
    box: (size, color, at, turn) => put(new THREE.BoxGeometry(...size), color, at, turn),
    rod: (wide, tall, color, at, turn) => put(new THREE.CylinderGeometry(wide, wide, tall, 14), color, at, turn),
    crag: (above, below, tall, color, at) => put(new THREE.CylinderGeometry(above, below, tall, 6), color, at).rotation.set(spread(roll, 0.22), roll() * 3, spread(roll, 0.22)),
    rock: (wide, color, at) => put(new THREE.DodecahedronGeometry(wide, 0), color, at).rotation.set(roll() * 3, roll() * 3, 0),
    leaf: (wide, color, at) => put(new THREE.IcosahedronGeometry(wide, 1), color, at).rotation.set(roll() * 3, roll() * 3, 0),
    cone: (above, below, tall, color, at) => put(new THREE.CylinderGeometry(above, below, tall, 12), color, at),
  }, roll, beside, walls, said, climb, whole);
  return { model, high, low: Boolean(low), known, lying: look === FLAT };
}
