// Ledges, stairs and pits: floor that is higher or lower than the rest. #2360.
//
// `table.js` hands in THREE, as it does for the rocks and the walls. A pit is only painted,
// by `paintPits`: the mat has no hole in it.

/** How high one square of height (5 feet) is drawn. Less than it is wide, or a balcony hides the room. */
export const STEP = 0.6;
const TREADS = 4;

/** `at(x, z)` is how high the table is there, for `board`. A pit counts as the floor. */
export function groundLevel(board) {
  const up = new Map((board.heights || []).flatMap((h) => h.squares.map((sq) => [sq.join(), Math.max(0, h.up) * STEP])));
  const at = (x, z) => up.get(`${Math.floor(x)},${Math.floor(z)}`) || 0;
  return {
    at,
    top: Math.max(0, ...up.values()),
    /** For what stands on a line, or for a big creature: the highest it touches. */
    over: (x, z, half = 0.1) => {
      let best = 0;
      for (let a = x - half; a <= x + half + 0.001; a += Math.min(1, 2 * half)) {
        for (let b = z - half; b <= z + half + 0.001; b += Math.min(1, 2 * half)) best = Math.max(best, at(a, b));
      }
      return best;
    },
  };
}

/** Which way stairs climb: towards the highest square beside them, away from the lowest. */
export function climbs([x, y], level) {
  const rise = ([dx, dy]) => level.at(x + 0.5 + dx, y + 0.5 + dy) - level.at(x + 0.5 - dx, y + 0.5 - dy);
  return [[1, 0], [-1, 0], [0, 1], [0, -1]].reduce((a, b) => (rise(b) > rise(a) ? b : a));
}

/**
 * One block for every raised square, its top a piece of the painted map. Each mesh says in
 * `userData` which square it is, and turns to glass as a wall does.
 */
export function makeHeights(THREE, board, level, { side, map }) {
  const group = new THREE.Group();
  const top = (sq, x, z, wide, deep, y) => {
    const face = new THREE.PlaneGeometry(wide, deep).rotateX(-Math.PI / 2);
    const uv = face.attributes.uv;
    const spot = face.attributes.position;
    for (let i = 0; i < uv.count; i++) {
      uv.setXY(i, (x + spot.getX(i)) / board.width, 1 - (z + spot.getZ(i)) / board.height);
    }
    const mesh = new THREE.Mesh(face, new THREE.MeshStandardMaterial({ map, roughness: 0.92 }));
    mesh.position.set(x, y + 0.002, z);
    add(sq, mesh);
  };
  const add = (sq, mesh) => {
    mesh.castShadow = mesh.receiveShadow = true;
    Object.assign(mesh.userData, { wall: sq.join(), raised: sq });
    group.add(mesh);
  };
  const block = (sq, x, z, wide, deep, high) => {
    const shape = new THREE.BoxGeometry(wide, high, deep);
    const uv = shape.attributes.uv;
    for (let i = 0; i < uv.count; i++) uv.setY(i, uv.getY(i) * high);
    const mesh = new THREE.Mesh(shape, new THREE.MeshStandardMaterial({ map: side, roughness: 0.9 }));
    mesh.position.set(x, high / 2, z);
    add(sq, mesh);
    top(sq, x, z, wide, deep, high);
  };
  for (const { up, slope, squares } of board.heights || []) {
    for (const sq of squares) {
      const [x, z] = [sq[0] + 0.5, sq[1] + 0.5];
      const high = Math.max(0, up) * STEP;
      if (!slope) {
        if (high) block(sq, x, z, 1, 1, high);
        continue;
      }
      // From half a step below what it is to half a step above, so that both ends meet.
      const [dx, dz] = climbs(sq, level);
      for (let i = 0; i < TREADS; i++) {
        const along = (i + 0.5) / TREADS - 0.5;
        const y = Math.max(0.04, high + along * STEP);
        block(sq, x + dx * along, z + dz * along, dx ? 1 / TREADS : 1, dz ? 1 / TREADS : 1, y);
      }
    }
  }
  return group;
}

/** What `makeHeights` drew, for the page's check: each square and how many steps up its top is. */
export function drawnHeights(group) {
  const tops = new Map();
  for (const mesh of group.children) {
    const y = mesh.position.y + (mesh.geometry.parameters.depth === undefined ? 0 : mesh.geometry.parameters.height / 2);
    tops.set(mesh.userData.wall, Math.max(tops.get(mesh.userData.wall) || 0, y));
  }
  return [...tops].map(([at, y]) => `${at}:${(y / STEP).toFixed(1)}`).sort().join(" ");
}

/** Pits on the painted map: a dark floor, and inside each edge the wall that goes down to it. */
export function paintPits(c, heights, px) {
  const deep = new Map((heights || []).filter((h) => h.up < 0).flatMap((h) => h.squares.map((sq) => [sq.join(), h])));
  for (const [at, { up, slope }] of deep) {
    const [x, y] = at.split(",").map(Number);
    c.fillStyle = `rgba(14, 10, 9, ${slope ? 0.35 : Math.min(0.92, 0.6 + 0.08 * -up)})`;
    c.fillRect(x * px, y * px, px, px);
  }
  for (const [at, { up }] of deep) {
    const [x, y] = at.split(",").map(Number);
    const higher = (dx, dy) => (deep.get(`${x + dx},${y + dy}`)?.up ?? 0) > up;
    const wall = px * Math.min(0.42, 0.16 + 0.07 * -up);
    for (const [dx, dy] of [[0, -1], [-1, 0], [0, 1], [1, 0]]) {
      if (!higher(dx, dy)) continue;
      // From the edge inward, narrower at a corner, where the next wall begins.
      const [ex, ey] = [(x + (dx > 0)) * px, (y + (dy > 0)) * px];
      const [ax, ay] = [Math.abs(dy), Math.abs(dx)];
      const [near, far] = [higher(-ax, -ay) ? wall : 0, higher(ax, ay) ? wall : 0];
      const shade = c.createLinearGradient(ex, ey, ex - dx * wall, ey - dy * wall);
      // Lit from one side, as the table is.
      const light = dx + dy < 0 ? 46 : 30;
      shade.addColorStop(0, `hsl(34, 16%, ${light}%)`);
      shade.addColorStop(1, `hsl(30, 14%, ${light / 3}%)`);
      c.fillStyle = shade;
      c.beginPath();
      c.moveTo(ex, ey);
      c.lineTo(ex + ax * px, ey + ay * px);
      c.lineTo(ex + ax * (px - far) - dx * wall, ey + ay * (px - far) - dy * wall);
      c.lineTo(ex + ax * near - dx * wall, ey + ay * near - dy * wall);
      c.fill();
      c.strokeStyle = "#d8c8a6";
      c.lineWidth = Math.max(3, px / 18);
      c.beginPath();
      c.moveTo(ex, ey);
      c.lineTo(ex + ax * px, ey + ay * px);
      c.stroke();
    }
  }
}
