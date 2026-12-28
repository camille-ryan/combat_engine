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

const floorOf = (word) => FLOORS.find(([like]) => like.test(word))?.[1];

/** For the flat board: a plain colour, or nothing for a word nobody knows. */
export function floorColour(word) {
  const look = floorOf(word.toLowerCase());
  return look ? `hsl(${look.tone[0]} ${look.tone[1]}% ${look.tone[2] - 18}%)` : "";
}

/**
 * Paint the floors of a map, `px` to a square. The first covers the most ground and lies
 * under the others, whose edges are soft: a road is no row of tiles.
 */
export function paintFloors(c, floors, px, roll) {
  const known = floors.map((f) => ({ ...f, look: floorOf(f.of.toLowerCase()) })).filter((f) => f.look)
    .sort((a, b) => b.squares.length - a.squares.length);
  known.forEach(({ look, squares }, n) => {
    const [hue, sat, light] = look.tone;
    for (const [x, y] of squares) {
      const at = [(x + 0.5) * px, (y + 0.5) * px];
      const shade = (a) => `hsla(${hue}, ${sat}%, ${light}%, ${a})`;
      if (n === 0) {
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
      for (let i = 0; i < 12 && look.specks; i++) {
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

/** What lies or grows there: how high it is, and how to build one square of it. */
const GROWS = [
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
  [/brush|bush|foliage|undergrowth|thicket|hedge/, { high: 0.5, low: true, build(k, roll) {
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
  [/pillar|column/, { high: 1.35, build(k, roll) {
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
  // Whatever word a map has that is none of these: a block, with its name on its card.
  [ANY, { high: 0.6, build: (k) => k.box([0.8, 0.6, 0.8], "#8a7a62", [0, 0.3, 0]) }],
];

const spread = (roll, wide) => (roll() - 0.5) * wide;
const pale = (roll) => `hsl(${36 + roll() * 8}, 7%, ${54 + roll() * 10}%)`;
const stone = (roll) => `hsl(${210 + roll() * 20}, 5%, ${50 + roll() * 16}%)`;

/**
 * One square of it. `low` in what comes back says it is pressed down where somebody
 * stands, for a mini in the brush has to be seen. `beside` are the ways, as [x, y] steps,
 * to the squares next to it with the same on them, and `walls` to those with a wall.
 */
export function makeLand(THREE, word, roll, beside = [], walls = []) {
  const [like, { high, low, build }] = GROWS.find(([known]) => known.test(word.toLowerCase()));
  const model = new THREE.Group();
  const put = (shape, color, at, turn) => {
    const mesh = new THREE.Mesh(shape, new THREE.MeshStandardMaterial({ color, roughness: 0.92, flatShading: true }));
    mesh.position.set(...at);
    if (turn) mesh.rotation.set(...turn);
    mesh.castShadow = mesh.receiveShadow = true;
    model.add(mesh);
    return mesh;
  };
  build({
    box: (size, color, at, turn) => put(new THREE.BoxGeometry(...size), color, at, turn),
    rod: (wide, tall, color, at, turn) => put(new THREE.CylinderGeometry(wide, wide, tall, 14), color, at, turn),
    crag: (above, below, tall, color, at) => put(new THREE.CylinderGeometry(above, below, tall, 6), color, at).rotation.set(spread(roll, 0.22), roll() * 3, spread(roll, 0.22)),
    rock: (wide, color, at) => put(new THREE.DodecahedronGeometry(wide, 0), color, at).rotation.set(roll() * 3, roll() * 3, 0),
    leaf: (wide, color, at) => put(new THREE.IcosahedronGeometry(wide, 1), color, at).rotation.set(roll() * 3, roll() * 3, 0),
    cone: (above, below, tall, color, at) => put(new THREE.CylinderGeometry(above, below, tall, 12), color, at),
  }, roll, beside, walls);
  return { model, high, low: Boolean(low), known: like !== ANY };
}
