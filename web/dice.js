/**
 * The dice themselves: d4, d6, d8, d10, d12 and d20, as shapes with numbers on.
 *
 * `makeDie(THREE, sides)` returns the shape and, for each face, its number, which way it
 * points, and which way is up for somebody reading it. `paintDie(die, colour)` is the
 * picture that wraps round it. `THREE` is handed in, since only `table.js` loads it.
 *
 * Nothing here rolls. The server has already said what came up.
 */

const TURN = Math.PI * 2;
const GOLD = (1 + Math.sqrt(5)) / 2;
const BOTH = [-1, 1];
const CELL = 256;
/** How much of its cell in the picture a face fills. */
const FILL = 0.47;

function pinched() {
  // A d10 is two five-sided points, joined on a zigzag. Its faces are only flat at this pinch.
  const dip = (1 - Math.cos(TURN / 10)) / (1 + Math.cos(TURN / 10));
  const belt = [...Array(10).keys()].map((i) => [
    Math.cos((i * TURN) / 10), i % 2 ? dip : -dip, Math.sin((i * TURN) / 10),
  ]);
  return [[0, 1, 0], [0, -1, 0], ...belt];
}

const spun = (a, b) => BOTH.flatMap((i) => BOTH.flatMap((j) => [[0, i * a, j * b], [i * a, j * b, 0], [j * b, 0, i * a]]));
const cube = () => BOTH.flatMap((x) => BOTH.flatMap((y) => BOTH.map((z) => [x, y, z])));

/** The corners of each die, and how far they are from its middle. */
const CORNERS = {
  4: [() => cube().filter(([x, y, z]) => x * y * z > 0), 0.52],
  6: [cube, 0.5],
  8: [() => BOTH.flatMap((n) => [[n, 0, 0], [0, n, 0], [0, 0, n]]), 0.46],
  10: [pinched, 0.46],
  12: [() => [...cube(), ...spun(1 / GOLD, GOLD)], 0.45],
  20: [() => spun(1, GOLD), 0.46],
};

export const hasDie = (sides) => sides in CORNERS;

/** Every flat side of a solid with these corners, each as its corners in order round it. */
function sidesOf(THREE, corners) {
  const found = [];
  for (let i = 0; i < corners.length; i++) {
    for (let j = i + 1; j < corners.length; j++) {
      for (let k = j + 1; k < corners.length; k++) {
        const out = new THREE.Plane().setFromCoplanarPoints(corners[i], corners[j], corners[k]);
        if (out.normal.lengthSq() < 0.5) continue;
        if (out.constant > 0) out.negate();
        if (corners.some((p) => out.distanceToPoint(p) > 1e-3)) continue;
        if (found.some((f) => f.out.dot(out.normal) > 0.999)) continue;
        const rim = corners.filter((p) => Math.abs(out.distanceToPoint(p)) < 1e-3);
        const middle = rim.reduce((sum, p) => sum.add(p), new THREE.Vector3()).divideScalar(rim.length);
        const x = rim[0].clone().sub(middle).normalize();
        const y = out.normal.clone().cross(x);
        const turn = (p) => {
          const d = p.clone().sub(middle);
          return Math.atan2(d.dot(y), d.dot(x));
        };
        rim.sort((a, b) => turn(a) - turn(b));
        found.push({ number: 0, out: out.normal.clone(), middle, rim });
      }
    }
  }
  return found;
}

export function makeDie(THREE, sides) {
  const [corners, wide] = CORNERS[sides];
  const points = corners().map((p) => new THREE.Vector3(...p));
  const far = Math.max(...points.map((p) => p.length()));
  for (const p of points) p.multiplyScalar(wide / far);
  const faces = sidesOf(THREE, points);

  // Opposite faces add up to one more than the highest, as on a real die. High and low
  // take turns, so neither side is the lucky one. A d4 has no opposite faces.
  let next = 1;
  for (const face of faces) {
    if (face.number) continue;
    const other = faces.find((f) => f.out.dot(face.out) < -0.99);
    face.number = other && next % 2 === 0 ? sides + 1 - next : next;
    if (other) other.number = sides + 1 - face.number;
    next += 1;
  }

  const across = 5;
  const down = Math.ceil(sides / across);
  const at = [];
  const uv = [];
  faces.forEach((face, i) => {
    const { middle, rim, out } = face;
    // Read with a point at the top, but a square with an edge at the top.
    const tip = rim.reduce((a, b) => (b.distanceTo(middle) > a.distanceTo(middle) + 1e-4 ? b : a));
    const top = rim.length === 4 && sides === 6 ? rim[0].clone().add(rim[1]).divideScalar(2) : tip;
    face.up = top.clone().sub(middle).normalize();
    const right = face.up.clone().cross(out);
    const size = Math.max(...rim.map((p) => p.distanceTo(middle)));
    face.flat = rim.map((p) => {
      const d = p.clone().sub(middle).multiplyScalar(FILL / size);
      return [(i % across) + 0.5 + d.dot(right), Math.floor(i / across) + 0.5 + d.dot(face.up)];
    });
    face.cell = [(i % across) + 0.5, Math.floor(i / across) + 0.5];
    for (let k = 1; k < rim.length - 1; k++) {
      for (const n of [0, k, k + 1]) {
        at.push(...rim[n].toArray());
        uv.push(face.flat[n][0] / across, face.flat[n][1] / down);
      }
    }
  });
  const shape = new THREE.BufferGeometry();
  shape.setAttribute("position", new THREE.Float32BufferAttribute(at, 3));
  shape.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  shape.computeVertexNormals();
  return { sides, shape, faces, across, down, rests: faces[0].out.dot(faces[0].middle) };
}

/** How far it is from the middle of a face to its nearest edge, in the picture. */
function room({ flat, cell }) {
  return Math.min(...flat.map(([x1, y1], i) => {
    const [x2, y2] = flat[(i + 1) % flat.length];
    const cross = (x2 - x1) * (cell[1] - y1) - (y2 - y1) * (cell[0] - x1);
    return Math.abs(cross) / Math.hypot(x2 - x1, y2 - y1);
  }));
}

export function paintDie({ sides, faces, across, down }, colour) {
  const el = document.createElement("canvas");
  el.width = across * CELL;
  el.height = down * CELL;
  const c = el.getContext("2d");
  const y = (up) => el.height - up * CELL;
  c.fillStyle = colour;
  c.fillRect(0, 0, el.width, el.height);
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.lineJoin = "round";
  for (const face of faces) {
    c.beginPath();
    for (const [px, py] of face.flat) c.lineTo(px * CELL, y(py));
    c.closePath();
    c.strokeStyle = "rgba(255,244,220,.45)";
    c.lineWidth = 7;
    c.stroke();
    const tall = Math.min(150, room(face) * CELL * 1.8);
    const [px, py] = [face.cell[0] * CELL, y(face.cell[1])];
    c.font = `900 ${tall}px Georgia, serif`;
    c.fillStyle = face.number === sides ? "#ffd75e" : "#fff6e2";
    c.fillText(face.number, px, py + 4);
    // So that a 6 and a 9 can be told apart.
    if (sides > 6 && (face.number === 6 || face.number === 9)) {
      c.fillRect(px - tall * 0.25, py + tall * 0.43, tall * 0.5, tall * 0.08);
    }
  }
  return el;
}
