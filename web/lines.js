// Walls and fences that stand on the line between two squares. #2416.
//
// `table.js` hands in THREE, as it does for the rocks and the statues.

/** The line two squares share: its middle, and whether it runs down the board or across. */
export function lineOf([[ax, ay], [bx, by]]) {
  const down = ay === by;
  return { down, x: down ? Math.max(ax, bx) : ax + 0.5, y: down ? ay + 0.5 : Math.max(ay, by) };
}

/** What a line is, for its card. */
export const lineThing = ({ kind, what, does }) => ({ kind, label: what || `a ${kind}`, does, line: true });

/**
 * Where a post belongs: at every end and corner. A straight run needs none in a wall, whose
 * pieces meet flush, and has them everywhere in a fence.
 */
export function postsOf(edges) {
  const ends = new Map();
  for (const edge of edges) {
    const { down, x, y } = lineOf(edge.squares);
    for (const way of [-0.5, 0.5]) {
      const at = down ? `${x},${y + way}` : `${x + way},${y}`;
      ends.set(at, [...(ends.get(at) || []), { down, edge }]);
    }
  }
  return [...ends].filter(([, met]) => met.length !== 2 || met[0].down !== met[1].down
    || met.some(({ edge }) => edge.kind === "fence"))
    .map(([at, met]) => ({ at: at.split(",").map(Number), edge: (met.find(({ edge }) => edge.kind === "wall") || met[0]).edge }));
}

/** All of them, in one group. A piece says in `userData` which line it is and what is known of it. */
export function makeLines(THREE, edges, brick) {
  const group = new THREE.Group();
  const stone = () => new THREE.MeshStandardMaterial({ color: "#9b9382", roughness: 0.9 });
  const bricks = () => new THREE.MeshStandardMaterial({ map: brick, roughness: 0.9 });
  const iron = new THREE.MeshStandardMaterial({ color: "#6d737c", roughness: 0.5, metalness: 0.35 });
  const piece = (edge, shape, paint, x, y, z) => {
    const mesh = new THREE.Mesh(shape, paint);
    mesh.position.set(x, y, z);
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.userData.thing = lineThing(edge);
    mesh.userData.drawn = `${edge.squares.map((sq) => sq.join()).join(";")}:${edge.kind}`;
    // It turns to glass when it hides a mini, as any wall does.
    if (edge.kind === "wall") mesh.userData.wall = `line${edge.squares.join(";")}`;
    group.add(mesh);
    return mesh;
  };
  const box = (down, long, high, thick) => new THREE.BoxGeometry(down ? thick : long, high, down ? long : thick);
  for (const edge of edges) {
    const { down, x, y: z } = lineOf(edge.squares);
    if (edge.kind === "wall") {
      piece(edge, box(down, 1, 0.8, 0.16), bricks(), x, 0.4, z);
      piece(edge, box(down, 1, 0.08, 0.22), stone(), x, 0.84, z);
      continue;
    }
    if (edge.kind === "railing") {
      // Low enough to swing over.
      for (const along of [-0.36, -0.12, 0.12, 0.36]) {
        piece(edge, box(down, 0.08, 0.36, 0.1), stone(), down ? x : x + along, 0.18, down ? z + along : z);
      }
      piece(edge, box(down, 1, 0.08, 0.18), stone(), x, 0.4, z);
      continue;
    }
    for (const up of [0.2, 0.8]) piece(edge, box(down, 1, 0.05, 0.06), iron, x, up, z);
    for (const along of [-0.3, -0.1, 0.1, 0.3]) {
      piece(edge, new THREE.CylinderGeometry(0.025, 0.025, 0.85, 6), iron, down ? x : x + along, 0.425, down ? z + along : z);
    }
    // Between the bars is still the fence, to whoever points at it.
    piece(edge, box(down, 1, 0.85, 0.06), new THREE.MeshBasicMaterial({ visible: false }), x, 0.425, z).castShadow = false;
  }
  for (const { at: [x, z], edge } of postsOf(edges)) {
    if (edge.kind === "wall") {
      piece(edge, new THREE.BoxGeometry(0.24, 0.92, 0.24), stone(), x, 0.46, z);
    } else if (edge.kind === "railing") {
      piece(edge, new THREE.BoxGeometry(0.2, 0.52, 0.2), stone(), x, 0.26, z);
    } else {
      piece(edge, new THREE.CylinderGeometry(0.05, 0.05, 0.95, 8), iron, x, 0.475, z);
    }
  }
  return group;
}
