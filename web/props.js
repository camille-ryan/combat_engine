/** Small models for the things of a room that are dangerous: a brazier, a hearth, a statue.
 *
 * Each stands in the middle of a square one across, on the floor, and is no higher than a mini.
 * `table.js` hands Three over, so that it stays the only file that loads it. All drawn here.
 */

const STONE = "#8b857a";
const DARK = "#2b2723";
const WOOD = "#7a5230";
const IRON = "#4a4c52";

/** What sort of thing it is: how to build it. `api/dangers.py` picks the word. */
const BUILD = {
  brazier(k) {
    for (const turn of [0, 1, 2]) {
      const a = (turn * 2 * Math.PI) / 3;
      k.rod(0.025, 0.42, IRON, [Math.sin(a) * 0.17, 0.2, Math.cos(a) * 0.17], [Math.cos(a) * 0.3, 0, -Math.sin(a) * 0.3]);
    }
    k.rod(0.27, 0.16, IRON, [0, 0.44, 0], null, 0.16);
    k.fire([0, 0.5, 0], 0.9);
  },
  hearth(k) {
    k.box([0.84, 0.12, 0.5], STONE, [0, 0.06, 0]);
    k.box([0.18, 0.5, 0.44], STONE, [-0.33, 0.35, 0]);
    k.box([0.18, 0.5, 0.44], STONE, [0.33, 0.35, 0]);
    k.box([0.5, 0.5, 0.04], DARK, [0, 0.35, 0]);
    k.box([0.92, 0.14, 0.52], STONE, [0, 0.67, 0]);
    k.box([0.44, 0.28, 0.32], STONE, [0, 0.86, -0.06]);
    // Both sides burn, so the fire shows whichever way the table is turned.
    for (const z of [-0.13, 0.13]) k.fire([0, 0.12, z], 0.85);
  },
  campfire(k) {
    for (let i = 0; i < 8; i++) {
      const a = (i * Math.PI) / 4;
      k.rock(0.09, STONE, [Math.sin(a) * 0.36, 0.05, Math.cos(a) * 0.36]);
    }
    k.rod(0.05, 0.5, WOOD, [0, 0.07, 0], [Math.PI / 2, 0, 0.6]);
    k.rod(0.05, 0.5, WOOD, [0, 0.12, 0], [Math.PI / 2, 0, -0.7]);
    k.fire([0, 0.1, 0], 1.1);
  },
  table(k) {
    k.box([0.86, 0.06, 0.6], WOOD, [0, 0.42, 0]);
    for (const x of [-0.36, 0.36]) for (const z of [-0.23, 0.23]) k.box([0.07, 0.4, 0.07], WOOD, [x, 0.2, z]);
    k.rod(0.05, 0.14, "#5e8f6a", [0.18, 0.52, 0.06], null, 0.03);
    k.rod(0.07, 0.08, "#a8743f", [-0.16, 0.49, -0.08]);
  },
  statue(k, colour) {
    k.box([0.56, 0.14, 0.56], STONE, [0, 0.07, 0]);
    k.rod(0.1, 0.56, colour || IRON, [0, 0.42, 0], null, 0.21);
    k.box([0.4, 0.09, 0.14], colour || IRON, [0, 0.66, 0]);
    k.ball(0.11, colour || IRON, [0, 0.82, 0]);
  },
  pillar(k, colour) {
    k.box([0.6, 0.1, 0.6], colour || STONE, [0, 0.05, 0]);
    k.rod(0.2, 0.84, colour || STONE, [0, 0.5, 0], null, 0.23);
    k.box([0.54, 0.1, 0.54], colour || STONE, [0, 0.95, 0]);
  },
  /** In the corner: anybody may stand here, and what else lies here must show. */
  plant(k) {
    for (const [x, z, r] of [[-0.3, -0.3, 0.16], [-0.14, -0.36, 0.11], [-0.36, -0.13, 0.1]]) {
      k.rock(r, "#4d7a3a", [x, r * 0.8, z]);
    }
  },
  tree(k) {
    k.rod(0.07, 0.5, WOOD, [0, 0.25, 0], null, 0.12);
    k.rock(0.34, "#4d7a3a", [0, 0.72, 0]);
    k.rock(0.22, "#5c8c46", [0.2, 0.56, 0.1]);
    k.rock(0.2, "#446c34", [-0.19, 0.6, -0.08]);
  },
  cauldron(k, colour) {
    k.ball(0.3, IRON, [0, 0.3, 0]);
    k.rod(0.25, 0.07, IRON, [0, 0.53, 0], null, 0.28);
    k.rod(0.22, 0.02, colour || "#6fae3f", [0, 0.57, 0]);
  },
  boulder(k, colour) {
    k.rock(0.4, colour || STONE, [0, 0.32, 0]);
  },
  engine(k) {
    k.box([0.7, 0.4, 0.5], IRON, [0, 0.2, 0]);
    k.rod(0.2, 0.1, "#8c6a35", [0, 0.24, 0.29], [Math.PI / 2, 0, 0]);
    k.rod(0.07, 0.5, DARK, [-0.2, 0.62, -0.08]);
    k.rod(0.05, 0.36, DARK, [0.14, 0.55, -0.1]);
  },
};

/** The model, or `null` for a word there is no model for. `colour` is for those with no
 * colour of their own. */
export function makeProp(THREE, what, colour) {
  if (!Object.hasOwn(BUILD, what)) return null;
  const all = new THREE.Group();
  const put = (shape, paint, [x, y, z], turn) => {
    const mesh = new THREE.Mesh(shape, new THREE.MeshStandardMaterial({ roughness: 0.85, flatShading: true, ...paint }));
    mesh.position.set(x, y, z);
    if (turn) mesh.rotation.set(...turn);
    mesh.castShadow = mesh.receiveShadow = true;
    // The pointer goes through it, to the square it stands on.
    mesh.raycast = () => {};
    all.add(mesh);
    return mesh;
  };
  BUILD[what]({
    box: (size, color, at, turn) => put(new THREE.BoxGeometry(...size), { color }, at, turn),
    rod: (wide, high, color, at, turn, foot = wide) => put(new THREE.CylinderGeometry(wide, foot, high, 14), { color }, at, turn),
    ball: (wide, color, at) => put(new THREE.SphereGeometry(wide, 14, 10), { color, flatShading: false }, at),
    rock: (wide, color, at) => put(new THREE.DodecahedronGeometry(wide, 0), { color }, at),
    fire: ([x, y, z], big) => {
      for (const [wide, high, color, dx] of [[0.17, 0.42, "#ff5a1f", 0], [0.11, 0.3, "#ff9a2e", 0.05], [0.09, 0.26, "#ff7a1f", -0.09], [0.06, 0.2, "#ffe08a", 0.01]]) {
        const h = high * big;
        put(new THREE.ConeGeometry(wide * big, h, 7), { color, emissive: color, emissiveIntensity: 0.9 }, [x + dx * big, y + h / 2, z + dx * 0.6]).castShadow = false;
      }
    },
  }, colour);
  return all;
}
