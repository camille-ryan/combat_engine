/**
 * The tabletop: the same snapshot `board.js` draws, as paper minis on a table.
 *
 * `createTable(host)` returns `show(snapshot)`, which puts everything where the snapshot
 * says, and `play(events)`, which acts out one turn's events. **`show` is the truth and
 * `play` is theatre**: a turn is always followed by a `show`, so an event this file
 * misreads costs one wrong hop and never a creature left in the wrong square.
 *
 * Draws only when something changed. A board nobody is touching costs nothing.
 *
 * `host.dataset` mirrors what is on the canvas, because nothing outside can read a canvas
 * back: `stands`, `down`, `playing`, `where` (each stand's middle, off the stand itself),
 * `lit` (how many squares of each tone), `over` (the square under the pointer) and `dice`
 * (the last few rolls, `event:sides:number,number`, each number read off the face that is
 * turned to the viewer).
 *
 * `counters` is who has which counters by their base (`id:word,word`), and `clear` is the
 * wall squares gone see-through because somebody is behind them.
 *
 * It knows no rules. `light(marks)` colours squares it is told to, and `onPick(square)`
 * says where somebody clicked.
 */

import * as THREE from "./vendor/three/three.module.js";
import { reached, stepMs, turnTo } from "./anim.js";
import { doorsOf } from "./board.js";
import {
  nearestSquare,
  onBoard,
  squaresOutline,
  squaresToWorld,
  nameSpot,
  worldDelta,
  worldToSquare,
  standsStill,
} from "./coords.js";
import { countersFor, paintCounter } from "./counters.js";
import { hasDie, makeDie, paintDie } from "./dice.js";
import { dressed } from "./looks.js";
import { dice, MINI_ASPECT, MINI_HEIGHT, paintMini, seedOf } from "./minis.js";
import { climbOf, isFloor, makeLand, paintFloors } from "./land.js";
import { drawnHeights, groundLevel, makeHeights, paintPits } from "./heights.js";
import { lineOf, makeLines } from "./lines.js";
import { makeProp } from "./props.js";

const TILT = 0.66;
const LENS = 20;
//: A square narrower than this many dots is too small to tell two minis apart, and the view
//: a fight opens on makes it this wide if everybody still fits.
const SMALL = 32;
const NEAR = 52;
const SIDE = { pc: "#4b9bff", npc: "#ff6a4d", apart: "#b987ff" };
const sideOf = (actor) => (actor.apart && SIDE.apart) || SIDE[actor.side] || SIDE.npc;
const ZONES = ["#8f6bff", "#39c0a5", "#ffb02e", "#ff5f9e"];
/** What a danger of the room is made of, where its page's numbers say. */
const STUFF = {
  water: "#2f8fe0", fire: "#ff5a1f", cold: "#9be4ff", acid: "#c3e02a", poison: "#4fae3a", lightning: "#ffe14a",
  thunder: "#7f8bd0", radiant: "#fff0a0", necrotic: "#4a2f5c", psychic: "#e06ad0", force: "#8f6bff", hole: "#1c1410",
  blood: "#a3161a",
  task: "#ffd23f",
};
const TALL = { tiny: 1.05, small: 1.4, medium: 1.8, large: 2.8, huge: 3.8, gargantuan: 4.8 };
/** How far a picture lights itself, so it reads whichever way the table is turned. */
const GLOW = 0.42;
//: Lit squares: fill, how solid, and how high they lie. `pick` marks the ones that are
//: somewhere to click, against the ones that only show what a click would do.
const TONES = {
  "mv-free": { colour: "#35c46f", fill: 0.3, lift: 0.05, pick: true },
  "mv-risky": { colour: "#f0b429", fill: 0.38, lift: 0.05, pick: true },
  "mv-answer": { colour: "#4b8dff", fill: 0.42, lift: 0.05, pick: true },
  "mv-about": { colour: "#ffd23f", fill: 0.6, lift: 0.05 },
  "hl-affected": { colour: "#ff5a5a", fill: 0.36, lift: 0.056, pick: true },
  "hl-place": { colour: "#4b8dff", fill: 0.42, lift: 0.056, pick: true },
  "hl-target": { colour: "#ffd23f", fill: 0.6, lift: 0.059, pick: true },
  "hl-reach": { colour: "#ff8a3c", fill: 0.34, lift: 0.054 },
  "hl-path": { colour: "#4aa3ff", fill: 0.5, lift: 0.062 },
  "hl-origin": { colour: "#ffd75e", fill: 0.15, lift: 0.062 },
  "hl-hit": { colour: "#ff2020", fill: 0.62, lift: 0.068 },
};
/** "27 + 3 = 30 damage", so the dice on the table and the number beside them agree. */
function addsUp(rolled, amount) {
  const sum = rolled.reduce((a, b) => a + b, 0);
  if (sum === amount) return `${amount} damage`;
  // Less than was rolled may be a penalty or a halving, and the page is not told which.
  return sum < amount ? `${sum} + ${amount - sum} = ${amount} damage` : `${sum} rolled, ${amount} damage`;
}

/** Further than this between press and release is a drag, not a click. */
const DRAG = 5;
// How far above itself a square is pointed at, as a share of its height on the screen. #2454.
const LIFT = 0.2;
const CARD_THICK = 0.035;
/** How much of a card is down in its base: the tab under the feet, and no more. */
const SUNK = 0.06;
const BASE_THICK = 0.1;

const ease = (t) => t * t * (3 - 2 * t);
const thud = (t) => (t < 0.75 ? (t / 0.75) ** 2 : 1 - Math.sin(((t - 0.75) / 0.25) * Math.PI) * 0.05);

// ---------------------------------------------------------------- textures

function paint(w, h, draw) {
  const el = document.createElement("canvas");
  el.width = w;
  el.height = h;
  draw(el.getContext("2d"), w, h);
  return textureOf(el);
}

function textureOf(el) {
  const t = new THREE.CanvasTexture(el);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function planks() {
  const roll = dice(7);
  return paint(1024, 1024, (c, w, h) => {
    for (let i = 0; i < 8; i++) {
      const y = (i * h) / 8;
      c.fillStyle = `hsl(${22 + roll() * 6} 38% ${17 + roll() * 5}%)`;
      c.fillRect(0, y, w, h / 8);
      for (let j = 0; j < 46; j++) {
        c.strokeStyle = `rgba(${roll() < 0.5 ? "0,0,0" : "255,200,140"},${0.03 + roll() * 0.07})`;
        c.lineWidth = 1 + roll() * 2;
        const at = y + (roll() * h) / 8;
        c.beginPath();
        c.moveTo(0, at);
        c.bezierCurveTo(w / 3, at + roll() * 10 - 5, (2 * w) / 3, at + roll() * 10 - 5, w, at);
        c.stroke();
      }
      c.fillStyle = "rgba(0,0,0,.55)";
      c.fillRect(0, y, w, 3);
    }
  });
}

/** The printed battle map: flagstones, with an inked grid. */
function battleMat(width, height, rough, floors, shaded, lying, heights) {
  const px = Math.min(112, Math.floor(4096 / Math.max(width, height)));
  const roll = dice(seedOf(`${width}x${height}`));
  return paint(width * px, height * px, (c, w, h) => {
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        c.fillStyle = `hsl(${36 + roll() * 8} ${16 + roll() * 6}% ${61 + roll() * 7}%)`;
        c.fillRect(x * px, y * px, px, px);
        c.strokeStyle = "rgba(70,55,40,.22)";
        c.lineWidth = 2;
        if (roll() < 0.3) {
          const a = x * px + roll() * px;
          const b = y * px + roll() * px;
          c.beginPath();
          c.moveTo(a, b);
          c.lineTo(a + (roll() - 0.5) * px * 0.7, b + (roll() - 0.5) * px * 0.7);
          c.stroke();
        }
      }
    }
    const land = paintFloors(c, floors, px, roll);
    paintFloors(c, lying, px, roll, floors);
    for (const [x, y] of rough) {
      c.fillStyle = "rgba(96,72,44,.5)";
      c.fillRect(x * px, y * px, px, px);
    }
    for (const [x, y] of shaded) {
      c.fillStyle = "rgba(24, 34, 14, .3)";
      c.fillRect(x * px, y * px, px, px);
    }
    paintPits(c, heights, px);
    c.strokeStyle = land ? "rgba(30, 32, 18, .42)" : "rgba(52,40,30,.7)";
    c.lineWidth = Math.max(2, px / 36);
    for (let x = 0; x <= width; x++) {
      c.beginPath();
      c.moveTo(x * px, 0);
      c.lineTo(x * px, h);
      c.stroke();
    }
    for (let y = 0; y <= height; y++) {
      c.beginPath();
      c.moveTo(0, y * px);
      c.lineTo(w, y * px);
      c.stroke();
    }
  });
}

function bricks() {
  const roll = dice(3);
  return paint(256, 256, (c) => {
    c.fillStyle = "#4b4740";
    c.fillRect(0, 0, 256, 256);
    for (let r = 0; r < 4; r++) {
      for (let i = -1; i < 3; i++) {
        c.fillStyle = `hsl(38 9% ${46 + roll() * 14}%)`;
        c.beginPath();
        c.roundRect(i * 128 + (r % 2) * 64 + 5, r * 64 + 5, 118, 54, 9);
        c.fill();
      }
    }
  });
}

function trapTile() {
  return paint(256, 256, (c) => {
    c.fillStyle = "#f4ecd8";
    c.fillRect(0, 0, 256, 256);
    c.strokeStyle = "#c23a2b";
    c.lineWidth = 16;
    c.strokeRect(16, 16, 224, 224);
    c.fillStyle = "#c23a2b";
    c.font = "900 170px Georgia, serif";
    c.textAlign = "center";
    c.fillText("!", 128, 188);
  });
}

/** One lit square: a wash with a solid rim. */
function litTile({ colour, fill }) {
  return paint(128, 128, (c) => {
    c.fillStyle = colour;
    c.globalAlpha = fill;
    c.fillRect(5, 5, 118, 118);
    c.globalAlpha = 0.95;
    c.strokeStyle = colour;
    c.lineWidth = 7;
    c.strokeRect(8, 8, 112, 112);
  });
}

function words(text, colour, wide) {
  return paint(wide, 128, (c) => {
    c.font = "900 84px Georgia, serif";
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.lineJoin = "round";
    c.lineWidth = 18;
    c.strokeStyle = "#1c1412";
    c.strokeText(text, wide / 2, 66);
    c.fillStyle = colour;
    c.fillText(text, wide / 2, 66);
  });
}

/** Counters: how big across, and how far apart. */
const COUNTER = 0.36;
/** How solid a wall is while it hides somebody. */
const GLASS = 0.3;
const DIE_COLOUR = { pc: "#2c66b8", npc: "#a93226" };
/** How much bigger a die is once lifted to be read. */
const DIE_LIFTED = 1.5;
/** How much floor a die needs, and how far apart they are held up. */
const DIE_ROOM = 0.42;
const DIE_GAP = 1.05;
const DICE_ACROSS = 5;
const DICE_KEPT = 40;

function throwAway(object) {
  object.traverse((o) => {
    if (o.geometry) o.geometry.dispose();
    for (const m of [o.material].flat()) {
      if (!m) continue;
      if (m.map && !m.map.userData.kept) m.map.dispose();
      m.dispose();
    }
  });
  object.removeFromParent();
}

// ------------------------------------------------------------------- table

export function createTable(host, { onHover = () => {}, onPoint, onPick, showsDice = () => false } = {}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#120d0b");
  const camera = new THREE.PerspectiveCamera(LENS, 1, 1, 400);

  scene.add(new THREE.HemisphereLight("#fff1dc", "#5b4636", 1.5));
  const lamp = new THREE.DirectionalLight("#ffe2b8", 2.5);
  lamp.castShadow = true;
  lamp.shadow.mapSize.set(2048, 2048);
  lamp.shadow.bias = -0.0008;
  lamp.shadow.normalBias = 0.02;
  scene.add(lamp, lamp.target);

  const wood = planks();
  wood.wrapS = wood.wrapT = THREE.RepeatWrapping;
  wood.repeat.set(5, 5);
  const top = new THREE.Mesh(
    new THREE.PlaneGeometry(130, 130),
    new THREE.MeshStandardMaterial({ map: wood, roughness: 0.75 }),
  );
  top.rotation.x = -Math.PI / 2;
  top.position.y = -0.13;
  top.receiveShadow = true;
  scene.add(top);

  const keep = (texture) => {
    texture.userData.kept = true;
    return texture;
  };
  const brick = keep(bricks());
  brick.wrapS = brick.wrapT = THREE.RepeatWrapping;
  const trapFace = keep(trapTile());
  const counterFaces = new Map();
  const disc = new THREE.CircleGeometry(COUNTER / 2, 28);
  const dieKinds = new Map();
  /** A die of so many sides in one side's colour, made the first time it is rolled. */
  function dieKind(sides, side) {
    const key = `${sides}${side}`;
    if (!dieKinds.has(key)) {
      const die = makeDie(THREE, sides);
      const map = keep(textureOf(paintDie(die, DIE_COLOUR[side])));
      const skin = new THREE.MeshStandardMaterial({
        map, emissive: "#ffffff", emissiveMap: map, emissiveIntensity: 0.3, roughness: 0.35, flatShading: true,
      });
      dieKinds.set(key, { ...die, skin });
    }
    return dieKinds.get(key);
  }

  /** How high the table is at a place. */
  let level = groundLevel({});
  const ground = new THREE.Group();
  const overlay = new THREE.Group();
  const effects = new THREE.Group();
  const marks = new THREE.Group();
  scene.add(ground, overlay, marks, effects);

  const flat = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
  const tones = {};
  for (const [name, tone] of Object.entries(TONES)) {
    tones[name] = new THREE.MeshBasicMaterial({ map: keep(litTile(tone)), transparent: true, depthWrite: false });
  }
  const cursor = new THREE.Mesh(
    flat,
    new THREE.MeshBasicMaterial({ map: keep(litTile({ colour: "#fff3c4", fill: 0.12 })), transparent: true, depthWrite: false }),
  );
  cursor.position.y = 0.074;
  cursor.visible = false;
  scene.add(cursor);

  const stands = new Map();
  /** The traps in sight, with as much of a stand as a blow at one needs. #2076. */
  const plates = new Map();
  const prints = new Map();
  const view = { yaw: Math.PI / 4, zoom: 1, panX: 0, panZ: 0 };
  //: Which fight the view was set for, and whether it is still as it was set.
  let opened = null;
  let untouched = true;
  let size = { width: 0, height: 0 };
  let walls = [];
  let doorways = 0;
  /** Each square of what grows or lies on a map. */
  let grown = [];
  // What a wall, rough ground or shadow does, by its square. #2326.
  let does = new Map();
  let groundKey = "";
  let turn = 0;
  let current = null;

  // -------------------------------------------------------------- the clock

  const moving = new Set();
  let asked = false;

  function draw() {
    if (asked) return;
    asked = true;
    requestAnimationFrame((now) => {
      asked = false;
      for (const m of [...moving]) {
        m.start ??= now;
        const t = Math.min(1, (now - m.start) / m.ms);
        m.step(t);
        if (t === 1) {
          moving.delete(m);
          m.done();
        }
      }
      renderer.render(scene, camera);
      if (moving.size) draw();
    });
  }

  /** The canvas is only full until the browser has shown it. #2348. */
  const forPicture = () => host.isConnected && renderer.render(scene, camera);
  addEventListener("picture", forPicture);

  function tween(ms, step, floats = false) {
    if (ms <= 0) {
      step(1);
      draw();
      return Promise.resolve();
    }
    return new Promise((done) => {
      moving.add({ ms, step, done, floats, start: null });
      draw();
    });
  }

  /** Jump everything in the air to its end. */
  function settle() {
    for (const m of [...moving]) {
      // A number still floating up is about a blow that has landed. Let it finish.
      if (m.floats) continue;
      moving.delete(m);
      m.step(1);
      m.done();
    }
  }

  // ------------------------------------------------------------- the camera

  function aim() {
    const from = new THREE.Vector3(
      Math.sin(view.yaw) * Math.cos(TILT),
      Math.sin(TILT),
      Math.cos(view.yaw) * Math.cos(TILT),
    );
    // The nearest distance at which every corner of the board is in frame, measured on
    // the unpanned board so that panning does not also zoom. What is near looks bigger,
    // so the middle of the picture is not the middle of the board: `middle` slides
    // towards the viewer until there is as much room above the board as below it.
    const middle = new THREE.Vector3(size.width / 2, 0.4, size.height / 2);
    const lens = Math.tan((LENS * Math.PI) / 360) / Math.sin(TILT);
    let near = 5;
    let far = 200;
    for (let i = 0; i < 18; i++) {
      const d = (near + far) / 2;
      let seen;
      for (let n = 0; n < 4; n++) {
        camera.position.copy(from).multiplyScalar(d).add(middle);
        camera.lookAt(middle);
        camera.updateMatrixWorld();
        seen = extent();
        const slide = -((seen.top + seen.bottom) / 2) * d * lens;
        middle.x += Math.sin(view.yaw) * slide;
        middle.z += Math.cos(view.yaw) * slide;
      }
      if (Math.max(seen.side, seen.top, -seen.bottom) <= 0.98) far = d;
      else near = d;
    }
    // Never off the board, or there is nothing left to see and no way to tell where it went.
    const within = (at, most) => Math.max(0, Math.min(most, at));
    view.panX = within(middle.x + view.panX, size.width) - middle.x;
    view.panZ = within(middle.z + view.panZ, size.height) - middle.z;
    view.middle = middle;
    const target = middle.clone().add(new THREE.Vector3(view.panX, 0, view.panZ));
    camera.position.copy(from).multiplyScalar(far / view.zoom).add(target);
    camera.lookAt(target);
    camera.updateMatrixWorld();
    for (const s of stands.values()) {
      s.yaw.rotation.y = yawOf(s);
      behind(s);
      s.tray.rotation.y = view.yaw;
    }
    host.dataset.dots = dots().toFixed(1);
    seeThrough();
    draw();
  }

  /** One that can be seen through while it hides somebody, and is itself again after. */
  function clouded(mesh, glass) {
    const paint = mesh.material;
    // Fire and smoke are part clear as they are.
    const own = (paint.userData.own ??= { transparent: paint.transparent, opacity: paint.opacity, depthWrite: paint.depthWrite });
    if (Boolean(paint.userData.glass) === glass) return;
    paint.userData.glass = glass;
    Object.assign(paint, glass ? { transparent: true, opacity: own.opacity * GLASS, depthWrite: false } : own);
    paint.needsUpdate = true;
  }

  /** Make glass of any wall, tree or statue that stands between the viewer and a mini. */
  function seeThrough() {
    const blocks = [];
    ground.traverse((o) => o.isMesh && o.userData.wall && blocks.push(o));
    const hiding = new Set();
    // What can be walked past or through, each as one: a statue is many pieces.
    const loose = [...models, ...grown.filter((g) => !g.shut)].filter((m) => m.model.visible);
    const veiled = new Set();
    const side = new THREE.Vector3(Math.cos(view.yaw), 0, -Math.sin(view.yaw));
    const look = new THREE.Raycaster();
    ground.updateMatrixWorld();
    overlay.updateMatrixWorld();
    for (const s of stands.values()) {
      if (s.still) continue;
      for (const up of [0.1, 0.4, 0.75]) {
        for (const across of [-0.7, 0, 0.7]) {
          const spot = s.root.position.clone().add(s.spot.position).addScaledVector(side, across * s.radius);
          spot.y += up * (s.down ? 0.4 : s.tall) + (s.raised || 0);
          const to = spot.clone().sub(camera.position);
          look.far = to.length();
          look.set(camera.position, to.normalize());
          for (const hit of look.intersectObjects(blocks, false)) hiding.add(hit.object.userData.wall);
          for (const one of loose) if (!veiled.has(one) && look.intersectObject(one.model, true).length) veiled.add(one);
        }
      }
    }
    for (const block of blocks) clouded(block, hiding.has(block.userData.wall));
    for (const one of loose) one.model.traverse((o) => o.isMesh && clouded(o, veiled.has(one)));
    // As painted, not as meant.
    const clear = (m) => m.model.getObjectByProperty("isMesh", true).material;
    host.dataset.veiled = loose.filter((m) => clear(m).opacity < clear(m).userData.own.opacity).map((m) => m.at || `${m.what}@${m.x},${m.z}`).sort().join(" ");
    host.dataset.clear = [...hiding].sort().join(" ");
  }

  /** How far the board, with minis on it, goes in the picture: 1 is the edge. */
  function extent() {
    const seen = { side: 0, top: -Infinity, bottom: Infinity };
    for (const x of [0, size.width]) {
      for (const z of [0, size.height]) {
        for (const y of [0, TALL.medium + level.top]) {
          const p = new THREE.Vector3(x, y, z).project(camera);
          seen.side = Math.max(seen.side, Math.abs(p.x));
          seen.top = Math.max(seen.top, p.y);
          seen.bottom = Math.min(seen.bottom, p.y);
        }
      }
    }
    return seen;
  }

  let sliding = 0;

  /** How wide a square is in the picture, in dots, where the view is centred. */
  function dots() {
    const far = camera.position.distanceTo(new THREE.Vector3(view.panX, 0, view.panZ).add(view.middle));
    return host.clientHeight / (2 * far * Math.tan((LENS * Math.PI) / 360));
  }

  /**
   * The view a fight opens on. The whole board, unless its squares would be too small to
   * tell the minis apart: then as near as leaves everybody in sight, and no nearer than
   * `NEAR`. #2334.
   */
  function open() {
    sliding += 1;
    Object.assign(view, { zoom: 1, panX: 0, panZ: 0 });
    aim();
    const all = [...stands.values()].filter((s) => !s.still && !s.down).map((s) => s.root.position);
    if (!all.length || dots() >= SMALL) return;
    // The middle of them as the viewer sees it: left to right, and near to far.
    const [sin, cos] = [Math.sin(view.yaw), Math.cos(view.yaw)];
    const half = (put) => (Math.min(...all.map(put)) + Math.max(...all.map(put))) / 2;
    const across = half((p) => p.x * cos - p.z * sin);
    const back = half((p) => p.x * sin + p.z * cos);
    const put = (zoom) => {
      view.zoom = zoom;
      view.panX = across * cos + back * sin - view.middle.x;
      view.panZ = back * cos - across * sin - view.middle.z;
      aim();
    };
    const seen = () => all.every((p) => [0, TALL.medium].every((y) => {
      const at = new THREE.Vector3(p.x, y, p.z).project(camera);
      return Math.abs(at.x) < 0.88 && Math.abs(at.y) < 0.82;
    }));
    let least = 1;
    let most = Math.min(4, NEAR / dots());
    for (let i = 0; i < 7; i++) {
      const zoom = i ? (least + most) / 2 : most;
      put(zoom);
      if (seen()) least = zoom;
      else most = zoom;
      if (least === most) break;
    }
    if (least > 1) return put(least);
    Object.assign(view, { zoom: 1, panX: 0, panZ: 0 });
    aim();
  }

  /** Slide the view to these places, but only if one of them is out of sight. */
  function follow(places) {
    if (drag || !places.length) return;
    const hidden = (at) => {
      const p = new THREE.Vector3(at.x, 0.5, at.z).project(camera);
      return Math.abs(p.x) > 0.92 || Math.abs(p.y) > 0.86;
    };
    if (!places.some(hidden)) return;
    sliding += 1;
    const mine = sliding;
    const from = [view.panX, view.panZ];
    const mean = (axis) => places.reduce((sum, at) => sum + at[axis], 0) / places.length;
    const to = [mean("x") - view.middle.x, mean("z") - view.middle.z];
    tween(stepMs() && 420, (t) => {
      if (mine !== sliding || drag) return;
      view.panX = from[0] + (to[0] - from[0]) * ease(t);
      view.panZ = from[1] + (to[1] - from[1]) * ease(t);
      aim();
    });
  }

  function resize() {
    const w = host.clientWidth;
    const h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (untouched && opened !== null) open();
    else aim();
  }
  new ResizeObserver(resize).observe(host);

  let turning = Promise.resolve();
  function rotate(quarters) {
    turning = turning.then(() => {
      const from = view.yaw;
      return tween(380, (t) => {
        view.yaw = from + (ease(t) * quarters * Math.PI) / 2;
        aim();
        sideBySide();
      });
    });
  }

  /** The whole board, or from there back to whoever is on it. */
  function recentre() {
    untouched = false;
    if (view.zoom === 1 && !view.panX && !view.panZ) return open();
    sliding += 1;
    Object.assign(view, { zoom: 1, panX: 0, panZ: 0 });
    aim();
  }

  // -------------------------------------------------------------- the stands

  /**
   * Which way a stand is turned. The picture faces screen right, and a half turn shows
   * its back, which is printed mirrored -- so a mini looks where it is going.
   *
   * One lying down goes over **sideways** on screen. Straight back would show nothing
   * but the bottom of its base.
   */
  function yawOf(s) {
    if (s.still) return 0;
    if (s.down) return view.yaw + (s.lean > 0 ? -1 : 1) * (Math.PI / 2) + s.lean * 0.6;
    const right = s.face.x * Math.cos(view.yaw) - s.face.z * Math.sin(view.yaw);
    return view.yaw + (right >= 0 ? 0 : Math.PI) + s.lean;
  }

  function faceTo(s, dx, dz, ms = 0) {
    if ((!dx && !dz) || s.down || s.still) return Promise.resolve();
    s.face = { x: dx, z: dz };
    behind(s);
    for (const up of ridersOf(s)) faceTo(up, dx, dz, ms);
    const from = s.yaw.rotation.y;
    const by = yawOf(s) - from;
    if (Math.abs(by) < 0.01) return Promise.resolve();
    return tween(ms, (t) => {
      s.yaw.rotation.y = from + by * ease(t);
    });
  }

  function printOf(actor) {
    const recipe = dressed(actor);
    const key = JSON.stringify([recipe, Boolean(actor.bloodied)]);
    if (!prints.has(key)) {
      const { face, blank } = paintMini(recipe, { bloodied: actor.bloodied });
      prints.set(key, { key, face: keep(textureOf(face)), blank: keep(textureOf(blank)) });
    }
    return prints.get(key);
  }

  /** The bars of a gate, or the bare top of a wall, across these squares. */
  function across(squares, gate) {
    const spots = squares.map((sq) => squaresToWorld([sq]));
    const [x, y] = squares[0];
    const beside = walls.some(([a, b]) => a === x && Math.abs(b - y) === 1);
    const deep = spots.some((p) => p.z !== spots[0].z) || (spots.length === 1 && beside);
    const long = spots.length;
    const solid = walls.some(([a, b]) => a === x && b === y);
    const tall = gate ? 1.05 : solid ? 0.92 : 0.1;
    // Built along x, then turned the way it runs.
    const run = new THREE.Group();
    run.rotation.y = deep ? Math.PI / 2 : 0;
    const put = (shape, material, px, py) => {
      const mesh = new THREE.Mesh(shape, material);
      mesh.position.set(px, py, 0);
      mesh.castShadow = mesh.receiveShadow = true;
      run.add(mesh);
      return mesh;
    };
    if (gate) {
      const iron = new THREE.MeshStandardMaterial({ color: "#6d737c", roughness: 0.5, metalness: 0.35 });
      const rod = new THREE.CylinderGeometry(0.035, 0.035, tall, 8);
      for (let i = 0; i < long * 5; i++) put(rod, iron, (i + 0.5) / 5 - long / 2, tall / 2);
      for (const up of [0.2, 0.6, 1]) put(new THREE.BoxGeometry(long, 0.06, 0.09), iron, 0, up);
    }
    put(new THREE.BoxGeometry(long * 0.94, 0.05, 0.16), new THREE.MeshStandardMaterial({ color: "#1d1a1c" }), 0, tall + 0.05);
    return { run, put, tall, long };
  }

  /**
   * One square of a cage or a railing: a post in the middle, and rails halfway to each
   * square of the same fence beside it. It turns corners, where a gate runs straight.
   */
  function railing([x, y], squares) {
    const has = (dx, dy) => squares.some(([a, b]) => a === x + dx && b === y + dy);
    const ways = [[1, 0], [-1, 0], [0, 1], [0, -1]].filter(([dx, dy]) => has(dx, dy));
    for (const [dx, dy] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      if (has(dx, dy) && !has(dx, 0) && !has(0, dy)) ways.push([dx, dy]);
    }
    if (!ways.length) ways.push([1, 0], [-1, 0]);
    const iron = new THREE.MeshStandardMaterial({ color: "#6d737c", roughness: 0.5, metalness: 0.35 });
    const post = new THREE.Group();
    const put = (onto, shape, px, py) => {
      const mesh = new THREE.Mesh(shape, iron);
      mesh.position.set(px, py, 0);
      mesh.castShadow = mesh.receiveShadow = true;
      onto.add(mesh);
    };
    put(post, new THREE.CylinderGeometry(0.05, 0.05, 0.95, 8), 0, 0.475);
    for (const [dx, dy] of ways) {
      const side = new THREE.Group();
      const long = Math.hypot(dx, dy) / 2;
      // Built along x, then turned to its neighbour.
      side.rotation.y = -Math.atan2(dy, dx);
      for (const up of [0.2, 0.8]) put(side, new THREE.BoxGeometry(long, 0.05, 0.06), long / 2, up);
      for (const along of [0.4, 0.8]) put(side, new THREE.CylinderGeometry(0.025, 0.025, 0.85, 6), long * along, 0.425);
      post.add(side);
    }
    return { post, ways: ways.length };
  }

  /**
   * A gate, or a wall that can be hit: no figure and no base, only the thing itself across
   * its squares and a bar on top for its hit points. A wall's bricks are on the ground
   * already. It answers to all a mini does, but stands still, and sinks when it breaks.
   */
  function makeBarrier(actor, at) {
    const { run, put, tall, long } = across(actor.squares, actor.mini.shape === "gate");
    const root = new THREE.Group();
    const yaw = new THREE.Group();
    const tip = new THREE.Group();
    root.add(yaw);
    yaw.add(tip);
    tip.add(run);
    const health = put(new THREE.BoxGeometry(1, 0.05, 0.12), new THREE.MeshBasicMaterial({ color: sideOf(actor) }), 0, tall + 0.08);
    const glow = new THREE.Group();
    const tray = new THREE.Group();
    root.add(glow, tray);
    root.traverse((o) => {
      o.userData.actor = actor.id;
    });
    scene.add(root);
    return {
      id: actor.id, root, yaw, tip, glow, tray, health, tall, long, still: true,
      card: new THREE.Group(), counters: [], radius: at.span / 2, span: at.span,
      size: actor.size, over: actor.squares.join(";"), flat: 0, lean: 0,
      face: { x: 1, z: 0 }, down: false, print: "", full: 1,
    };
  }

  function makeStand(actor, span) {
    const radius = 0.45 * span;
    const tall = TALL[actor.size] || TALL.medium;
    const root = new THREE.Group();
    // Moved from the middle of its square where somebody else stands there too.
    const spot = new THREE.Group();
    root.add(spot);
    const yaw = new THREE.Group();
    // Tipping happens round the back edge of the base, not its middle.
    const tip = new THREE.Group();
    tip.position.z = -radius;
    const upright = new THREE.Group();
    upright.position.z = radius;
    spot.add(yaw);
    yaw.add(tip);
    tip.add(upright);

    const base = new THREE.Mesh(
      new THREE.CylinderGeometry(radius * 0.96, radius, BASE_THICK, 48),
      new THREE.MeshStandardMaterial({ color: "#1d1a1c", roughness: 0.45 }),
    );
    base.position.y = BASE_THICK / 2;
    base.castShadow = base.receiveShadow = true;
    const health = new THREE.Mesh(
      new THREE.BufferGeometry(),
      new THREE.MeshBasicMaterial({ color: sideOf(actor) }),
    );
    health.rotation.x = -Math.PI / 2;
    health.position.y = BASE_THICK + 0.006;

    const glow = new THREE.Mesh(
      new THREE.RingGeometry(radius * 1.03, radius * 1.2, 48),
      new THREE.MeshBasicMaterial({ color: "#ffd75e", transparent: true, opacity: 0.95 }),
    );
    glow.rotation.x = -Math.PI / 2;
    glow.position.y = 0.03;
    glow.visible = false;
    spot.add(glow);

    const paper = tall * MINI_HEIGHT;
    const plane = new THREE.PlaneGeometry(paper * MINI_ASPECT, paper);
    const card = new THREE.Group();
    for (const at of [-1, -0.5, 0, 0.5, 1]) {
      const sheet = new THREE.Mesh(
        plane,
        new THREE.MeshStandardMaterial({ alphaTest: 0.5, alphaToCoverage: true, side: THREE.DoubleSide, roughness: 0.95 }),
      );
      sheet.position.z = (at * CARD_THICK) / 2;
      sheet.castShadow = at === 0;
      sheet.userData.printed = Math.abs(at) === 1;
      card.add(sheet);
    }
    card.position.y = BASE_THICK + paper / 2 - tall * SUNK;
    upright.add(base, health, card);
    // Turned to the viewer apart from the figure, which faces where it is going.
    const tray = new THREE.Group();
    tray.rotation.y = view.yaw;
    spot.add(tray);
    root.traverse((o) => {
      o.userData.actor = actor.id;
    });
    scene.add(root);
    return {
      id: actor.id,
      root,
      spot,
      yaw,
      tip,
      card,
      health,
      glow,
      tray,
      counters: [],
      base,
      feet: card.position.y,
      raised: 0,
      radius,
      tall,
      span,
      size: actor.size,
      // How far over it goes before the head touches the table.
      flat: Math.PI / 2 + Math.atan(radius / tall),
      lean: (dice(seedOf(actor.id))() - 0.5) * 0.3,
      face: { x: actor.side === "pc" ? 1 : -1, z: 0 },
      down: false,
      print: "",
      full: 1,
    };
  }

  /**
   * Put a mini on another's back: the figure behind that one and so high that it looks out
   * over it, and its own ring inside the bigger base. `null` sets it down again. #2392.
   */
  function seat(s, mount) {
    if (s.still) return;
    s.raised = mount ? Math.max(0.3, 0.66 * (TALL[mount.size] || TALL.medium) - 0.4 * s.tall) : 0;
    s.card.position.y = s.feet + s.raised;
    if (mount) s.face = stands.get(mount.id)?.face || s.face;
    behind(s);
    s.base.visible = !mount;
    s.glow.position.y = mount ? BASE_THICK + 0.008 : 0.03;
  }

  /** The figure stands behind the one it rides, as the viewer sees it, whichever way it is turned. */
  function behind(s) {
    if (s.card && !s.still) s.card.position.z = s.raised ? -0.12 * (Math.sign(Math.cos(yawOf(s) - view.yaw)) || 1) : 0;
  }

  const ridersOf = (s) => [...stands.values()].filter((up) => up.raised && actors.get(up.id)?.rides === s.id);

  /** Whoever is on this one's back goes where it goes. */
  function carry(s) {
    for (const up of ridersOf(s)) up.root.position.copy(s.root.position);
  }

  /**
   * Two of a size in one square stand side by side and a little smaller, and a small one in
   * a big one's squares stands in front of it, on its base: from wherever the board is
   * looked at. `root` stays in the middle of the square, for all that measures. #2660.
   */
  function sideBySide() {
    const [sin, cos] = [Math.sin(view.yaw), Math.cos(view.yaw)];
    const here = [...stands.values()].filter((s) => s.spot && !actors.get(s.id)?.rides && !actors.get(s.id)?.dead)
      .sort((a, b) => (a.id < b.id ? -1 : 1));
    const apart = [];
    for (const s of here) {
      const mine = new Set((actors.get(s.id)?.squares || []).map(String));
      const others = here.filter((o) => o !== s && (actors.get(o.id)?.squares || []).some((sq) => mine.has(String(sq))));
      const big = others.find((o) => o.span > s.span);
      const row = here.filter((o) => o === s || (others.includes(o) && o.span === s.span));
      const n = row.indexOf(s);
      let across = (n - (row.length - 1) / 2) * 0.5 * s.span;
      let near = row.length > 1 ? n * 0.1 : 0;
      if (big) near += Math.max(0, 0.25 + (big.root.position.x - s.root.position.x) * sin + (big.root.position.z - s.root.position.z) * cos);
      s.spot.position.set(across * cos + near * sin, (big ? BASE_THICK : 0) + n * 0.012, near * cos - across * sin);
      s.spot.scale.setScalar(row.length > 1 ? 0.75 : 1);
      if (big || row.length > 1) apart.push(`${s.id}:${s.spot.position.x.toFixed(2)},${s.spot.position.z.toFixed(2)}`);
      for (const up of ridersOf(s)) {
        up.spot.position.copy(s.spot.position);
        up.spot.scale.copy(s.spot.scale);
      }
    }
    host.dataset.sharing = apart.join(" ");
  }

  function dress(s, actor) {
    if (s.still) return;
    const print = printOf(actor);
    if (s.print === print.key) return;
    s.print = print.key;
    s.holds = (actor.mini?.held || []).map((w) => w.slug).join("+");
    for (const sheet of s.card.children) {
      const map = sheet.userData.printed ? print.face : print.blank;
      sheet.material.map = map;
      sheet.material.emissive.set("#ffffff");
      sheet.material.emissiveMap = map;
      sheet.material.emissiveIntensity = GLOW;
      sheet.material.needsUpdate = true;
    }
  }

  function fade(s, gone) {
    for (const sheet of s.card.children) {
      sheet.material.color.set(gone ? "#8f8a88" : "#ffffff");
      sheet.material.emissiveIntensity = gone ? 0.12 : GLOW;
    }
  }

  /** Lay out a mini's counters in a row at the front of its base. */
  function lay(s, words) {
    if (s.counters.join() === words.join()) return;
    s.counters = words;
    s.tray.clear();
    words.forEach((word, i) => {
      if (!counterFaces.has(word)) {
        counterFaces.set(word, new THREE.MeshBasicMaterial({ map: keep(textureOf(paintCounter(word))) }));
      }
      const counter = new THREE.Mesh(disc, counterFaces.get(word));
      counter.position.set((i - (words.length - 1) / 2) * COUNTER * 1.05, 0.2, s.radius + 0.06);
      counter.rotation.x = -TILT;
      counter.userData.actor = s.id;
      s.tray.add(counter);
    });
  }

  /** The coloured part of the ring is the hit points left. */
  function setHealth(s, hp) {
    const part = Math.max(0, Math.min(1, hp / s.full));
    if (s.still) {
      const wide = s.long * 0.92;
      s.health.visible = part > 0;
      s.health.scale.x = Math.max(0.0001, wide * part);
      s.health.position.x = (wide * (part - 1)) / 2;
      return;
    }
    s.health.geometry.dispose();
    s.health.geometry = new THREE.RingGeometry(
      s.radius * 0.7, s.radius * 0.93, 48, 1, Math.PI / 2, Math.max(0.0001, part * Math.PI * 2),
    );
    s.health.visible = part > 0;
  }

  function tipTo(s, down, ms) {
    if (s.down === down) return Promise.resolve();
    s.down = down;
    if (s.still) {
      const was = s.tip.position.y;
      const to = down ? -s.tall - 0.4 : 0;
      return tween(ms, (t) => {
        s.tip.position.y = was + (to - was) * t;
      });
    }
    const from = s.tip.rotation.x;
    const to = down ? -s.flat : 0;
    const spun = s.yaw.rotation.y;
    // The short way round.
    const spin = Math.atan2(Math.sin(yawOf(s) - spun), Math.cos(yawOf(s) - spun));
    return tween(ms, (t) => {
      const e = down ? thud(t) : ease(t);
      const over = down ? e : 1 - e;
      s.tip.rotation.x = from + (to - from) * e;
      s.yaw.rotation.y = spun + spin * ease(t);
      // Slid back so the figure, not its base, lies across the square.
      s.tip.position.z = -s.radius + over * s.tall * 0.42;
    });
  }

  function spot(id) {
    for (const s of stands.values()) s.glow.visible = s.id === id;
    draw();
  }

  /** Lift one mini a little, so it can be found from the turn order. Null for none. */
  function peek(id) {
    for (const s of stands.values()) if (!s.still) s.tip.position.y = s.id === id ? 0.35 : 0;
    draw();
  }

  // --------------------------------------------------------- the lit squares

  let clickable = new Set();

  /** Colour these squares and no others: `[{ square, tone }]`. */
  const rim = new THREE.MeshBasicMaterial({ color: TONES["hl-affected"].colour });
  const plank = new THREE.BoxGeometry(1, 1, 1);

  /** A line round the outside of some squares. */
  function edge(squares) {
    for (const [x1, z1, x2, z2] of squaresOutline(squares)) {
      const bar = new THREE.Mesh(plank, rim);
      bar.scale.set(Math.abs(x2 - x1) + 0.07, 0.03, Math.abs(z2 - z1) + 0.07);
      bar.position.set((x1 + x2) / 2, 0.06 + level.over((x1 + x2) / 2, (z1 + z2) / 2), (z1 + z2) / 2);
      marks.add(bar);
    }
  }

  function light(list) {
    marks.clear();
    clickable = new Set();
    const count = {};
    // When there is somebody to pick out, the rest of the range is only its edge.
    const outlined = list.some(({ tone }) => tone === "hl-target");
    if (outlined) edge(list.filter(({ tone }) => tone === "hl-affected").map(({ square }) => square));
    for (const { square, tone } of list) {
      const { lift, pick } = TONES[tone];
      const { x, z } = squaresToWorld([square]);
      if (outlined && tone === "hl-affected") {
        clickable.add(square.join());
        count[tone] = (count[tone] || 0) + 1;
        continue;
      }
      const tile = new THREE.Mesh(flat, tones[tone]);
      // On top of the brush, or it would not be seen.
      tile.position.set(x, level.at(x, z) + lift + (grown.some((l) => l.low && l.at === square.join()) ? 0.4 : 0), z);
      tile.renderOrder = lift;
      marks.add(tile);
      if (pick) clickable.add(square.join());
      count[tone] = (count[tone] || 0) + 1;
    }
    host.dataset.lit = Object.entries(count).map(([tone, n]) => `${tone}:${n}`).join(" ");
    draw();
  }

  // -------------------------------------------------------------- the ground

  /** Each door that is drawn, by its squares, with a way to swing it. */
  const leaves = new Map();

  /** One leaf in a door of one square, two in a wider one. Each turns on its post. */
  function hang(door, x, z, long, deep) {
    const frame = new THREE.Group();
    frame.position.set(x, 0, z);
    frame.rotation.y = deep ? Math.PI / 2 : 0;
    ground.add(frame);
    const wood = () => new THREE.MeshStandardMaterial({ color: "#7a5230", roughness: 0.8 });
    const iron = () => new THREE.MeshStandardMaterial({ color: "#3b3f46", roughness: 0.5, metalness: 0.4 });
    const pair = long > 1 ? [-1, 1] : [-1];
    const wide = (long - 0.08) / pair.length;
    const hinges = pair.map((end) => {
      const hinge = new THREE.Group();
      hinge.position.x = (end * (long - 0.08)) / 2;
      const part = (w, h, d, at, y, look) => {
        const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), look());
        mesh.position.set(-end * at, y, 0);
        mesh.castShadow = mesh.receiveShadow = true;
        // It turns to glass like a wall, and says what it is when pointed at.
        Object.assign(mesh.userData, { ...(!door.bars && { wall: `door${door.squares.join(";")}` }), thing: door });
        if (!mesh.material.visible) mesh.castShadow = false;
        hinge.add(mesh);
      };
      const boards = Math.round(wide / (door.bars ? 0.17 : 0.24));
      for (let i = 0; i < boards; i++) {
        if (door.bars) part(0.05, 1.1, 0.05, ((i + 0.5) * wide) / boards, 0.58, iron);
        else part(wide / boards - 0.02, 1.1, 0.09, ((i + 0.5) * wide) / boards, 0.58, wood);
      }
      // Between the bars is still the portcullis, to whoever points at it.
      if (door.bars) part(wide, 1.1, 0.05, wide / 2, 0.58, () => new THREE.MeshBasicMaterial({ visible: false }));
      for (const y of [0.28, 0.88]) part(wide * 0.92, 0.07, 0.12, wide / 2, y, iron);
      if (door.locked && end === -1) part(0.16, 0.2, 0.2, wide - 0.14, 0.58, () => new THREE.MeshStandardMaterial({ color: "#d9b24a", roughness: 0.4, metalness: 0.5 }));
      if (door.barred) part(wide, 0.15, 0.24, wide / 2, 0.6, () => new THREE.MeshStandardMaterial({ color: "#4a3018", roughness: 0.9 }));
      frame.add(hinge);
      return { hinge, end };
    });
    /** `wideOpen` goes from 0, shut, to 1. `flat` lays it on the floor. */
    const swing = (wideOpen, flat = 0) => {
      for (const { hinge, end } of hinges) {
        // A portcullis goes up, and its foot stays in sight.
        if (door.bars) hinge.position.y = wideOpen * 0.95;
        hinge.scale.y = door.bars ? 1 - wideOpen * 0.7 : 1;
        hinge.rotation.set((flat * Math.PI) / 2, door.bars ? 0 : end * wideOpen * 1.75, 0);
      }
    };
    swing(door.shut ? 0 : 1);
    leaves.set(door.squares.map(String).sort().join(" "), { swing, shut: door.shut });
    host.dataset.doors = [...leaves].map(([at, one]) => `${at.replace(/ /g, ";")}:${one.shut ? "shut" : "open"}`).join(" ");
  }

  /** A door on the line between squares, with a slim post at each end. #2416. */
  function hangOnLine(door) {
    const at = door.sides.map(lineOf);
    const mid = (k) => at.reduce((sum, l) => sum + l[k], 0) / at.length;
    const [x, z, long, deep] = [mid("x"), mid("y"), at.length, at[0].down];
    hang(door, x, z, long, deep);
    for (const end of [-1, 1]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.2, 1.3, 0.2), new THREE.MeshStandardMaterial({ color: "#9b9382", roughness: 0.9 }));
      const off = (end * long) / 2;
      post.position.set(deep ? x : x + off, 0.65, deep ? z + off : z);
      post.castShadow = post.receiveShadow = true;
      ground.add(post);
    }
  }

  function buildGround(board) {
    does = new Map((board.ground || []).flatMap((g) => g.squares.map((sq) => [String(sq), g])));
    // Water is slow ground too, and has no stones lying on it.
    const wet = new Set((board.zones || []).filter((z) => z.made_of === "water").flatMap((z) => z.squares.map(String)));
    // What grows or lies on a map is drawn as itself, not as a wall or as loose stones.
    const land = (board.things || []).filter((t) => t.land);
    const drawn = new Set(land.flatMap((t) => t.squares.map(String)));
    const rough = (board.difficult || []).filter((sq) => !wet.has(String(sq)) && !drawn.has(String(sq)));
    const key = JSON.stringify([land, board.heights, board.floors, board.width, board.height, board.blocking, board.doorways, board.doors, board.edges, rough, board.obscuring, board.water]);
    if (key === groundKey) return false;
    groundKey = key;
    for (const o of [...ground.children]) throwAway(o);
    const { width, height } = board;
    size = { width, height };
    level = groundLevel(board);
    walls = board.blocking || [];
    doorways = 0;
    leaves.clear();
    delete host.dataset.doors;

    const edge = new THREE.MeshStandardMaterial({ color: "#3a2c22", roughness: 0.9 });
    const face = new THREE.MeshStandardMaterial({
      map: battleMat(width, height, rough, board.floors || [], land.filter((t) => !t.flat).flatMap((t) => t.squares),
        land.filter((t) => t.flat && isFloor(t.label)).map((t) => ({ of: t.label, squares: t.squares })), board.heights),
      roughness: 0.92,
    });
    const mat = new THREE.Mesh(new THREE.BoxGeometry(width, 0.12, height), [edge, edge, face, edge, edge, edge]);
    mat.position.set(width / 2, -0.06, height / 2);
    mat.receiveShadow = true;
    ground.add(mat);
    if (board.water) {
      // Up to the ankles of the minis, so that who stands where is still plain.
      const sheet = new THREE.Mesh(
        new THREE.PlaneGeometry(width, height),
        new THREE.MeshStandardMaterial({ color: "#3f86b5", transparent: true, opacity: 0.42, roughness: 0.15, depthWrite: false }),
      );
      sheet.rotation.x = -Math.PI / 2;
      sheet.position.set(width / 2, 0.16, height / 2);
      sheet.userData.level = true;
      ground.add(sheet);
    }

    const put = (mesh, x, y, z) => {
      mesh.position.set(x, y, z);
      mesh.castShadow = mesh.receiveShadow = true;
      ground.add(mesh);
      return mesh;
    };
    const wooden = new Set((board.doors || []).filter((d) => !d.sides?.length).flatMap((d) => d.squares.map(String)));
    const solid = new Set((board.blocking || []).map(String).filter((k) => !wooden.has(k)));
    grown = [];
    const [unknown, lies, climbs] = [new Set(), new Set(), []];
    for (const thing of land) {
      const same = new Set(thing.squares.map(String));
      const way = climbOf(thing.label, thing.squares, solid, thing.up);
      const along = way ? thing.squares.map(([x, y]) => x * way[0] + y * way[1]) : [0];
      const foot = Math.min(...along);
      const of = Math.max(...along) - foot + 1;
      const all = squaresToWorld(thing.squares);
      const wide = (n) => Math.max(...thing.squares.map((sq) => sq[n])) - Math.min(...thing.squares.map((sq) => sq[n])) + 1;
      if (way) climbs.push(`${thing.squares[0]}:${way}`);
      for (const sq of thing.squares) {
        const next = (all) => [[1, 0], [-1, 0], [0, 1], [0, -1]].filter(([a, b]) => all.has(`${sq[0] + a},${sq[1] + b}`));
        const { x, z } = squaresToWorld([sq]);
        const shut = solid.has(String(sq));
        const { model, high, low, known, lying } = makeLand(THREE, thing.label, dice(seedOf(`${thing.label}${sq}`)),
          { beside: next(same), walls: next(solid), flat: thing.flat, shut, brick,
            whole: { first: sq === thing.squares[0], x: all.x - x, z: all.z - z, wide: wide(0), deep: wide(1) },
            ...(way && { climb: { way, of, said: Boolean(thing.up) && !thing.up.includes(" or "), at: sq[0] * way[0] + sq[1] * way[1] - foot } }) });
        model.position.set(x, 0, z);
        model.traverse((o) => Object.assign(o.userData, { thing, ...(shut && o.isMesh && { wall: String(sq) }) }));
        ground.add(model);
        if (!known) unknown.add(thing.label);
        if (lying) lies.add(thing.label);
        // A ladder two squares wide is one ladder: the second square has nothing of its own.
        if (model.children.length) grown.push({ model, at: String(sq), high, low, shut });
      }
    }
    host.dataset.unknown = [...unknown].join(", ");
    host.dataset.climbs = climbs.join(" ");
    host.dataset.lying = [...lies].join(", ");
    host.dataset.land = land.map((t) => `${t.label}:${t.squares.length}`).join(" ");
    const bricks = (board.blocking || []).filter((sq) => !drawn.has(String(sq)) && !wooden.has(String(sq)));
    host.dataset.bricks = bricks.map(String).sort().join(" ");
    for (const sq of bricks) {
      const { x, z } = squaresToWorld([sq]);
      const wall = (mesh, y) => {
        put(mesh, x, y, z).userData.wall = sq.join();
      };
      // Low enough to see over: a mini behind one still shows its head.
      wall(new THREE.Mesh(new THREE.BoxGeometry(0.98, 0.8, 0.98), new THREE.MeshStandardMaterial({ map: brick, roughness: 0.9 })), 0.4);
      wall(new THREE.Mesh(new THREE.BoxGeometry(1.04, 0.12, 1.04), new THREE.MeshStandardMaterial({ color: "#9b9382", roughness: 0.9 })), 0.86);
    }
    const lines = makeLines(THREE, board.edges || [], brick);
    ground.add(lines);
    for (const door of doorsOf(board).filter((d) => d.line)) hangOnLine(door);
    // Read off the pieces, not off what was sent.
    host.dataset.lines = [...new Set(lines.children.map((m) => m.userData.drawn))].join(" ");
    // A way through: a stone sill where the wall would run, and a post on each side. With
    // them the pieces read as one wall, and nothing stands in front of a mini. #2149.
    for (const [gap, door] of [...(board.doorways || []).map((g) => [g]), ...doorsOf(board).filter((d) => !d.line).map((d) => [d.squares, d])]) {
      const { x, z } = squaresToWorld(gap);
      // One square doesn't say which way the wall runs. What stands beside it does.
      const [gx, gy] = gap[0];
      const deep = gap.length > 1 ? gx === gap[1][0] : [gy - 1, gy + 1].some((y) => solid.has(`${gx},${y}`));
      const long = gap.length;
      const stone = () => new THREE.MeshStandardMaterial({ color: "#9b9382", roughness: 0.9 });
      put(new THREE.Mesh(new THREE.BoxGeometry(deep ? 0.8 : long, 0.03, deep ? long : 0.8), stone()), x, 0.015, z);
      doorways += 1;
      for (const end of [-1, 1]) {
        const at = end * (long / 2 + 0.17);
        const [px, pz] = deep ? [x, z + at] : [x + at, z];
        const post = (mesh, y) => {
          put(mesh, px, y, pz).userData.wall = worldToSquare(px, pz).join();
        };
        post(new THREE.Mesh(new THREE.BoxGeometry(deep ? 1.12 : 0.34, 1.3, deep ? 0.34 : 1.12), new THREE.MeshStandardMaterial({ map: brick, roughness: 0.9 })), 0.65);
        post(new THREE.Mesh(new THREE.BoxGeometry(deep ? 1.2 : 0.42, 0.1, deep ? 0.42 : 1.2), stone()), 1.35);
      }
      if (door) hang(door, x, z, long, deep);
    }
    for (const sq of rough) {
      const { x, z } = squaresToWorld([sq]);
      const roll = dice(seedOf(sq.join()));
      for (let i = 0; i < 9; i++) {
        const r = 0.05 + roll() * 0.09;
        const stone = put(
          new THREE.Mesh(new THREE.IcosahedronGeometry(r, 0), new THREE.MeshStandardMaterial({ color: `hsl(34, 12%, ${Math.round(38 + roll() * 20)}%)`, flatShading: true })),
          x + (roll() - 0.5) * 0.8, r * 0.5, z + (roll() - 0.5) * 0.8,
        );
        stone.rotation.set(roll() * 3, roll() * 3, 0);
      }
    }
    // A curtain hides what is behind it, and is no fog.
    const fog = (board.obscuring || []).filter((sq) => !drawn.has(String(sq)));
    host.dataset.fog = fog.length;
    for (const sq of fog) {
      const { x, z } = squaresToWorld([sq]);
      const roll = dice(seedOf(`fog${sq.join()}`));
      for (let i = 0; i < 5; i++) {
        const puff = put(
          new THREE.Mesh(new THREE.SphereGeometry(0.2 + roll() * 0.18, 14, 10), new THREE.MeshStandardMaterial({ color: "#eef1f5", transparent: true, opacity: 0.42, depthWrite: false })),
          x + (roll() - 0.5) * 0.7, 0.15 + roll() * 0.35, z + (roll() - 0.5) * 0.7,
        );
        puff.castShadow = false;
      }
    }

    raise(ground, [mat]);
    const raised = makeHeights(THREE, board, level, { side: brick, map: face.map });
    ground.add(raised);
    host.dataset.heights = drawnHeights(raised);
    host.dataset.rough = rough.map(String).join(" ");
    const reach = Math.hypot(width, height) / 2 + 2;
    lamp.target.position.set(width / 2, 0, height / 2);
    lamp.position.set(width / 2 - reach * 0.7, reach * 1.6, height / 2 + reach * 0.25);
    Object.assign(lamp.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: reach * 4 });
    lamp.shadow.camera.updateProjectionMatrix();
    return true;
  }

  /** Put what was laid out on a flat table up onto its ledge. A line is as high as its higher side. */
  function raise(group, flatOnes = []) {
    if (!level.top) return;
    for (const o of group.children) {
      if (flatOnes.includes(o) || o.userData.level) continue;
      // The lines come as one group, of pieces with places of their own.
      if (!o.isMesh && !o.position.x && !o.position.z) raise(o);
      else o.position.y += level.over(o.position.x, o.position.z);
    }
  }

  /** The small models on the board, each with the middle of its squares and how wide it is. */
  let models = [];

  /** A model on its danger's squares, its front to the middle of the room. How high it is. */
  function setUp(zone, squares, board, colour) {
    const model = makeProp(THREE, zone.prop, zone.made_of && zone.made_of !== "fire" ? colour : "");
    if (!model) return 0;
    const { x, z, span } = squaresToWorld(squares);
    const big = 1 + (span - 1) * 0.7;
    model.scale.setScalar(big);
    model.position.set(x, 0, z);
    const [dx, dz] = [board.width / 2 - x, board.height / 2 - z];
    model.rotation.y = Math.abs(dx) > Math.abs(dz) ? (Math.sign(dx) * Math.PI) / 2 : dz < 0 ? Math.PI : 0;
    overlay.add(model);
    models.push({ model, x, z, span, what: zone.prop });
    return new THREE.Box3().setFromObject(model).max.y;
  }

  /** Whoever stands where a model is must be seen, so it steps aside for them. */
  function makeRoom() {
    for (const { model, x, z, span } of models) {
      model.visible = ![...stands.values()].some((s) => Math.max(
        Math.abs(s.root.position.x - x), Math.abs(s.root.position.z - z)) < (s.span + span) / 2 - 0.1);
    }
    const trodden = new Set([...stands.values()].filter((s) => !s.still).flatMap((s) => {
      const half = (s.span - 1) / 2;
      const [mx, mz] = [s.root.position.x - half, s.root.position.z - half];
      return Array.from({ length: s.span ** 2 }, (_, i) => worldToSquare(mx + (i % s.span), mz + Math.floor(i / s.span)).join());
    }));
    const pressed = [];
    for (const one of grown.filter((g) => g.low)) {
      one.model.scale.y = trodden.has(one.at) ? 0.35 : 1;
      if (trodden.has(one.at)) pressed.push(one.at);
    }
    host.dataset.pressed = pressed.sort().join(" ");
    host.dataset.props = models.map((m) => `${m.what}@${m.x},${m.z}:${m.model.visible ? "up" : "aside"}`).join(" ");
  }

  function buildOverlay(board, standing) {
    for (const o of [...overlay.children]) throwAway(o);
    models = [];
    const named = [];
    const spots = [];
    const faint = [];
    const taken = standing.flatMap((a) => (a.squares?.length ? a.squares : [a.square]));
    // Clear plastic templates, laid on the map.
    // Two braziers are one sort of thing, and share a colour. Two auras are not.
    const sort = (zone) => (zone.owner ? zone.id : zone.label);
    const sorts = [...new Set((board.zones || []).map(sort))];
    (board.zones || []).forEach((zone, i) => {
      const squares = onBoard(zone.squares, board);
      const colour = STUFF[zone.made_of] || ZONES[sorts.indexOf(sort(zone)) % ZONES.length];
      // One that takes most of the room would hide the map. Its rim and its card are enough.
      // A flood is what the floor is, and has to look it.
      const flood = ["water", "blood"].includes(zone.made_of) || /\b(pool|pond|lake)\b/i.test(zone.label || "");
      const vast = !flood && squares.length * 2 > board.width * board.height;
      const sheet = new THREE.MeshStandardMaterial({ color: colour, transparent: true, opacity: vast ? 0.05 : STUFF[zone.made_of] && zone.made_of !== "task" ? 0.45 : 0.24, roughness: 0.2, depthWrite: false });
      const rim = new THREE.MeshStandardMaterial({ color: colour, emissive: colour, emissiveIntensity: 0.5 });
      const lift = 0.012 + i * 0.006;
      if (vast) faint.push(zone.label);
      for (const sq of squares) {
        const { x, z } = squaresToWorld([sq]);
        const tile = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), sheet);
        tile.rotation.x = -Math.PI / 2;
        tile.position.set(x, lift, z);
        tile.userData.zone = zone;
        overlay.add(tile);
      }
      for (const [x1, z1, x2, z2] of squaresOutline(squares)) {
        const bar = new THREE.Mesh(new THREE.BoxGeometry(Math.abs(x2 - x1) + 0.05, 0.03, Math.abs(z2 - z1) + 0.05), rim);
        bar.position.set((x1 + x2) / 2, lift + 0.015, (z1 + z2) / 2);
        overlay.add(bar);
      }
      // A danger of the room itself says what it is. An aura has its hover card. #2155.
      if (!zone.owner && zone.label && squares.length) {
        const at = zone.prop_at?.length ? zone.prop_at : [];
        const high = at.length ? setUp(zone, at, board, colour) : 0;
        const wide = Math.max(320, 90 + zone.label.length * 46);
        const name = new THREE.Sprite(new THREE.SpriteMaterial({ map: words(zone.label, "#fff4dc", wide), transparent: true, depthWrite: false, depthTest: false }));
        // Over the walls too: half a name is no name.
        name.renderOrder = 1;
        const { x, z } = high ? squaresToWorld(at) : nameSpot(squares, taken);
        name.scale.set((0.6 * wide) / 128, 0.6, 1);
        name.position.set(x, high ? high + 0.25 : 0.4, z);
        // The pointer goes through the words to what is under them.
        name.raycast = () => {};
        overlay.add(name);
        named.push(`${zone.label} ${colour}`);
        spots.push(`${x},${z}`);
      }
    });
    host.dataset.named = named.join("|");
    host.dataset.namedAt = spots.join("|");
    host.dataset.faint = faint.join("|");
    // One nobody can attack has no hit points to show, and is no actor.
    const gates = (board.things || []).filter((t) => t.kind === "gate");
    for (const thing of gates) {
      const { run } = across(thing.squares, true);
      const { x, z } = squaresToWorld(thing.squares);
      run.position.set(x, 0, z);
      run.traverse((o) => { o.userData.thing = thing; });
      overlay.add(run);
    }
    host.dataset.gates = gates.map((t) => t.squares.join(";")).join(" ");
    const rails = [];
    plates.clear();
    for (const thing of (board.things || []).filter((t) => !t.land && t.kind !== "gate")) {
      for (const sq of thing.squares || []) {
        const { x, z } = squaresToWorld([sq]);
        if (thing.fence) {
          const { post, ways } = railing(sq, thing.squares);
          post.position.set(x, 0, z);
          post.traverse((o) => { o.userData.thing = thing; });
          overlay.add(post);
          rails.push(`${sq}:${ways}`);
          continue;
        }
        const model = thing.kind === "scenery" && makeProp(THREE, thing.label, "");
        if (model) {
          model.position.set(x, 0, z);
          model.userData.thing = thing;
          overlay.add(model);
          models.push({ model, x, z, span: 1, what: thing.label });
          continue;
        }
        let mesh;
        if (thing.kind === "trap") {
          const { x: mx, z: mz } = squaresToWorld(thing.squares);
          plates.set(thing.id, { root: { position: new THREE.Vector3(mx, 0, mz) }, tall: 0.3, radius: 0.5, span: 1, over: thing.over });
          mesh = new THREE.Mesh(
            new THREE.BoxGeometry(0.8, 0.04, 0.8),
            new THREE.MeshStandardMaterial({ map: trapFace, color: thing.sprung || thing.over ? "#8d8d8d" : "#ffffff", roughness: 0.9 }),
          );
          mesh.position.set(x, 0.03, z);
        } else if (thing.kind === "scenery") {
          mesh = new THREE.Mesh(new THREE.BoxGeometry(0.74, 0.6, 0.74), new THREE.MeshStandardMaterial({ color: "#8a6238", roughness: 0.85 }));
          mesh.position.set(x, 0.3, z);
        } else {
          mesh = new THREE.Mesh(
            new THREE.OctahedronGeometry(0.32, 0),
            new THREE.MeshStandardMaterial({ color: "#8fd0ff", emissive: "#3b8fd6", transparent: true, opacity: 0.7, flatShading: true }),
          );
          mesh.scale.y = 1.6;
          mesh.position.set(x, 0.6, z);
        }
        mesh.castShadow = mesh.receiveShadow = true;
        mesh.userData.thing = thing;
        overlay.add(mesh);
      }
    }
    raise(overlay);
    for (const plate of plates.values()) plate.root.position.y = level.at(plate.root.position.x, plate.root.position.z);
    host.dataset.fences = rails.join(" ");
    host.dataset.traps = [...plates].map(([id, p]) => `${id}${p.over ? ":over" : ""}`).join(" ");
  }

  // ----------------------------------------------------------------- showing

  let actors = new Map();

  /** How high somebody stands there: on the highest of the squares under them. */
  const footing = (s, x, z) => level.over(x, z, s.span > 1 ? (s.span - 1) / 2 : 0.1);

  function report() {
    host.dataset.stands = String([...stands.values()].filter((s) => !s.still).length);
    host.dataset.foes = [...stands.values()].filter((s) => `#${s.health.material.color.getHexString()}` === SIDE.npc).map((s) => s.id).join(" ");
    host.dataset.apart = [...stands.values()].filter((s) => `#${s.health.material.color.getHexString()}` === SIDE.apart).map((s) => s.id).join(" ");
    host.dataset.gone = [...stands.values()].filter((s) => s.gone).map((s) => s.id).join(" ");
    host.dataset.doorways = String(doorways);
    host.dataset.barriers = [...stands.values()].filter((s) => s.still && !s.down).map((s) => s.id).join(" ");
    host.dataset.down = String([...stands.values()].filter((s) => s.down).length);
    host.dataset.where = [...stands.values()]
      .map((s) => `${s.id}:${s.root.position.x},${s.root.position.z}`)
      .join(" ");
    host.dataset.held = [...stands.values()].filter((s) => s.holds).map((s) => `${s.id}:${s.holds}`).join(" ");
    host.dataset.counters = [...stands.values()]
      .filter((s) => s.counters.length)
      .map((s) => `${s.id}:${s.counters.join(",").replace(/ /g, "_")}`)
      .join(" ");
    makeRoom();
    sideBySide();
    seeThrough();
  }

  function show(snapshot) {
    turn += 1;
    walking.clear();
    settle();
    const fresh = buildGround(snapshot.board);
    buildOverlay(snapshot.board, snapshot.actors || []);
    actors = new Map((snapshot.actors || []).map((a) => [a.id, a]));

    for (const [id, s] of stands) {
      if (!actors.has(id)) {
        throwAway(s.root);
        stands.delete(id);
      }
    }
    for (const actor of actors.values()) {
      const at = squaresToWorld(actor.squares && actor.squares.length ? actor.squares : [actor.square]);
      let s = stands.get(actor.id);
      const still = standsStill(actor);
      if (s && (s.span !== at.span || s.size !== actor.size || (still && s.over !== actor.squares.join(";")))) {
        throwAway(s.root);
        s = null;
      }
      if (!s) {
        s = still ? makeBarrier(actor, at) : makeStand(actor, at.span);
        stands.set(actor.id, s);
        s.yaw.rotation.y = yawOf(s);
      }
      const mount = actors.get(actor.rides);
      const on = mount ? squaresToWorld(mount.squares) : at;
      s.root.position.set(on.x, footing(s, on.x, on.z), on.z);
      seat(s, mount);
      s.full = actor.hp_max || 1;
      dress(s, actor);
      s.health.material.color.set(sideOf(actor));
      setHealth(s, actor.hp);
      lay(s, countersFor(actor));
      const out = actor.dead || actor.hp <= 0;
      fade(s, out);
      // Taken off the board: its base stays, and says where.
      s.gone = !out && (actor.conditions || []).includes("removed");
      if (s.card) s.card.visible = !s.gone;
      tipTo(s, out || (!s.still && (actor.conditions || []).includes("prone")), 0);
      s.glow.visible = Boolean(actor.is_current) && !out;
    }
    report();
    const fight = snapshot.id || "";
    if (fight !== opened) {
      opened = fight;
      untouched = true;
      open();
    } else if (fresh) aim();
    const now = (snapshot.actors || []).find((a) => a.is_current)?.id;
    if (now !== current && stands.has(now)) follow([stands.get(now).root.position]);
    current = now;
    draw();
  }

  // ----------------------------------------------------------------- playing

  const above = (s) => (s.down ? 0.7 : s.tall + 0.25) + (s.raised || 0);

  function say(s, text, colour, ms, up = 0) {
    const at = s.spot ? s.root.position.clone().add(s.spot.position) : s.root.position;
    write(text, colour, at, s.root.position.y + above(s) + up, 0.7, ms * 5);
  }

  /** Words in the air over a spot, rising by `rise` and then fading. */
  function write(text, colour, at, from, rise, ms) {
    const wide = Math.max(320, 90 + text.length * 52);
    const label = new THREE.Sprite(new THREE.SpriteMaterial({ map: words(text, colour, wide), depthTest: false, transparent: true }));
    label.scale.set((0.6 * wide) / 128, 0.6, 1);
    effects.add(label);
    tween(ms, (t) => {
      label.position.set(at.x, from + t * rise, at.z);
      label.material.opacity = Math.min(1, (1 - t) / 0.3);
    }, true).then(() => throwAway(label));
  }

  // -------------------------------------------------------------------- dice

  //: Where dice are lying or held up, so the next ones do not land in them.
  const lying = new Set();

  /** Somewhere open for dice to stop, close to this mini and on the viewer's side of it. */
  function clearing(s) {
    const taken = [
      ...[...stands.values()].map((o) => ({ at: o.root.position, wide: o.radius })),
      ...walls.map((sq) => ({ at: squaresToWorld([sq]), wide: 0.6 })),
      ...lying,
    ];
    const near = s.radius + DIE_ROOM + 0.2;
    const spots = [];
    for (const out of [0, 0.7, 1.4, 2.1]) {
      for (const turn of [0.5, -0.5, 1, -1, 0, 1.6, -1.6]) {
        const a = view.yaw + turn;
        spots.push(new THREE.Vector3(
          s.root.position.x + Math.sin(a) * (near + out), 0, s.root.position.z + Math.cos(a) * (near + out),
        ));
        spots.at(-1).y = level.at(spots.at(-1).x, spots.at(-1).z);
      }
    }
    return spots.find((p) => taken.every(
      (o) => Math.hypot(p.x - o.at.x, p.z - o.at.z) > o.wide + DIE_ROOM,
    )) || spots[0];
  }

  /** The number on whichever face really looks at the viewer, not the one asked for. */
  function reads(mesh, die) {
    const eye = camera.position.clone().sub(mesh.position);
    const faces = (f) => f.out.clone().applyQuaternion(mesh.quaternion).dot(eye);
    return die.faces.reduce((best, f) => (faces(f) > faces(best) ? f : best)).number;
  }

  /** The turn that points a die's face along `out`, with its number upright along `up`. */
  function turned(face, out, up) {
    const local = new THREE.Matrix4().makeBasis(face.up.clone().cross(face.out), face.up, face.out);
    const world = new THREE.Matrix4().makeBasis(up.clone().cross(out), up, out);
    return new THREE.Quaternion().setFromRotationMatrix(world.multiply(local.transpose()));
  }

  /**
   * Roll dice from one mini to land beside another, then lift them and turn their numbers
   * to the viewer: seen from up here, a die lying flat shows its side better than its top.
   * Resolves once they can be read. They stay a little longer, then go. With dice switched
   * off it resolves at once, and nothing waits. #2329.
   */
  async function rollDice(from, beside, seq, sides, numbers, text, colour, ms) {
    if (!showsDice() || !hasDie(sides) || !numbers.length || numbers.some((n) => !(n >= 1 && n <= sides))) return;
    const die = dieKind(sides, actors.get(from.id)?.side === "pc" ? "pc" : "npc");
    const right = new THREE.Vector3(Math.cos(view.yaw), 0, -Math.sin(view.yaw));
    const away = new THREE.Vector3(-Math.sin(view.yaw), 0, -Math.cos(view.yaw));
    const end = clearing(beside);
    const start = from.root.position.clone();
    if (start.distanceTo(end) < 1.6) start.copy(end).addScaledVector(right, 2);
    const axle = new THREE.Vector3(end.z - start.z, 0, start.x - end.x).normalize();

    const across = Math.min(numbers.length, DICE_ACROSS);
    const lifted = numbers.length > 2 ? 1.15 : DIE_LIFTED;
    const gap = (DIE_GAP * lifted) / DIE_LIFTED;
    const middle = end.clone().setY(end.y + 1.15);
    const out = camera.position.clone().sub(middle).normalize();
    const up = new THREE.Vector3(0, 1, 0).addScaledVector(out, -out.y).normalize();
    // Square on, a d6 is a flat card. A little off, it is a block.
    const tilt = new THREE.Quaternion();
    if (sides === 6) tilt.setFromAxisAngle(up.clone().add(right).normalize(), 0.4);
    const spot = { at: end, wide: Math.max(DIE_ROOM, (across * gap) / 2) };
    lying.add(spot);

    const roll = dice(seq);
    const thrown = numbers.map((number, i) => {
      const face = die.faces.find((f) => f.number === number);
      const mesh = new THREE.Mesh(die.shape, die.skin);
      mesh.castShadow = true;
      effects.add(mesh);
      const along = i % DICE_ACROSS - (Math.min(across, numbers.length - i + (i % DICE_ACROSS)) - 1) / 2;
      const row = Math.floor(i / DICE_ACROSS);
      return {
        mesh,
        stop: end.clone().addScaledVector(right, along * 0.8).addScaledVector(away, row * 0.8 + roll() * 0.25),
        high: middle.clone().addScaledVector(right, along * gap).addScaledVector(up, row * gap),
        rest: turned(face, new THREE.Vector3(0, 1, 0), away),
        shown: tilt.clone().multiply(turned(face, out, up)),
        spins: 4 + roll() * 2,
        bounce: 1 + roll() * 0.6,
      };
    });
    const spin = new THREE.Quaternion();
    await tween(ms * 3.2, (t) => {
      const left = (1 - t) ** 2;
      for (const d of thrown) {
        d.mesh.position.lerpVectors(start, d.stop, 1 - left);
        d.mesh.position.y += die.rests + Math.abs(Math.cos(t * Math.PI * 2.5)) * d.bounce * left;
        spin.setFromAxisAngle(axle, -left * Math.PI * d.spins);
        d.mesh.quaternion.multiplyQuaternions(spin, d.rest);
      }
    });
    const low = thrown.map((d) => d.mesh.position.clone());
    await tween(ms * 1.1, (t) => {
      thrown.forEach((d, i) => {
        d.mesh.position.lerpVectors(low[i], d.high, ease(t));
        d.mesh.quaternion.slerpQuaternions(d.rest, d.shown, ease(t));
        d.mesh.scale.setScalar(1 + ease(t) * (lifted - 1));
      });
    });
    const kept = (host.dataset.dice || "").split(" ").filter(Boolean).slice(1 - DICE_KEPT);
    host.dataset.dice = [...kept, `${seq}:${sides}:${thrown.map((d) => reads(d.mesh, die)).join()}`].join(" ");
    const rows = Math.ceil(numbers.length / DICE_ACROSS);
    write(text, colour, middle, middle.y + 1.04 + (rows - 1) * gap, 0, ms * 7);
    tween(ms * 7, (t) => {
      for (const d of thrown) d.mesh.scale.setScalar(lifted * (t < 0.85 ? 1 : (1 - t) / 0.15 + 0.001));
    }, true).then(() => {
      lying.delete(spot);
      for (const d of thrown) d.mesh.removeFromParent();
      draw();
    });
    await tween(ms * 0.8, () => {});
  }

  /** Up a ledge before going onto it, and off it before going down. */
  const climb = (t, up) => ease(Math.max(0, Math.min(1, up ? t * 2 : t * 2 - 1)));

  function step(s, ev, walking, ms) {
    const { dx, dz } = worldDelta(ev.data.from, ev.data.to);
    const from = s.root.position.clone();
    if (walking) faceTo(s, dx, dz, ms * 0.8);
    const to = footing(s, from.x + dx, from.z + dz);
    return tween(ms * (walking ? 1.15 : 0.7), (t) => {
      const e = walking ? ease(t) : t;
      const y = from.y + (to - from.y) * climb(t, to > from.y);
      s.root.position.set(from.x + dx * e, y + (walking ? Math.sin(t * Math.PI) * 0.26 : 0), from.z + dz * e);
      carry(s);
      s.yaw.rotation.z = walking ? Math.sin(t * Math.PI * 2) * 0.09 : 0;
    });
  }

  /** The steps of the jump this one is part of, as far as they have come. */
  function sameJump(events, ev) {
    let run = [];
    for (const e of events) {
      if (e.actor !== ev.actor || !["moved", "move_start"].includes(e.kind)) continue;
      if (e.data?.leapt) run.push(e);
      else if (run.includes(ev)) break;
      else run = [];
    }
    return run;
  }

  /** One square of a jump, the `n`th of `of`: all of them together are one arc. #2555. */
  function leap(s, ev, n, of, ms) {
    const { dx, dz } = worldDelta(ev.data.from, ev.data.to);
    const from = s.root.position.clone();
    const high = 0.45 + 0.2 * of;
    const [low, to] = [footing(s, from.x, from.z), footing(s, from.x + dx, from.z + dz)];
    if (n === 1) faceTo(s, dx, dz, ms * 0.8);
    return tween(ms, (t) => {
      const y = n === of && t >= 1 ? 0 : Math.sin(((n - 1 + t) / of) * Math.PI) * high;
      s.root.position.set(from.x + dx * t, y + low + (to - low) * t, from.z + dz * t);
      carry(s);
      host.dataset.high = Math.max(Number(host.dataset.high || 0), y).toFixed(2);
    });
  }

  async function strike(s, foe, ms) {
    const dx = foe.root.position.x - s.root.position.x;
    const dz = foe.root.position.z - s.root.position.z;
    const far = Math.hypot(dx, dz);
    if (!far) return;
    await faceTo(s, dx, dz, ms * 0.7);
    const from = s.root.position.clone();
    const close = far < (s.span + foe.span) / 2 + 0.6;
    const lunge = (by) => (t) => {
      const e = Math.sin(t * Math.PI) * by;
      s.root.position.set(from.x + (dx / far) * e, from.y, from.z + (dz / far) * e);
      s.tip.rotation.x = s.down ? -s.flat : -Math.sin(t * Math.PI) * 0.06;
    };
    if (close) return tween(ms * 1.9, lunge(0.5));

    tween(ms * 1.2, lunge(-0.14));
    const bolt = new THREE.Mesh(new THREE.OctahedronGeometry(0.1), new THREE.MeshBasicMaterial({ color: "#ffe9a8" }));
    bolt.scale.z = 3;
    effects.add(bolt);
    const arc = Math.min(1.4, far * 0.12);
    const high = (t) => 0.85 + from.y + (foe.root.position.y - from.y) * t;
    await tween(Math.max(ms * 1.3, far * ms * 0.28), (t) => {
      bolt.position.set(from.x + dx * t, high(t) + Math.sin(t * Math.PI) * arc, from.z + dz * t);
      bolt.lookAt(from.x + dx * (t + 0.05), high(t + 0.05) + Math.sin((t + 0.05) * Math.PI) * arc, from.z + dz * (t + 0.05));
    });
    throwAway(bolt);
  }

  function rock(s, ms) {
    return tween(ms * 1.8, (t) => {
      s.yaw.rotation.z = Math.sin(t * Math.PI * 4) * 0.2 * (1 - t);
    });
  }

  /** Put down the counter for something that has just landed on a creature. */
  async function suffer(s, id, word, ms) {
    const actor = actors.get(id);
    if (!actor || (actor.conditions || []).includes(word)) return;
    // Only added to: the `show` after the turn is what takes a counter away.
    actors.set(id, { ...actor, conditions: [...(actor.conditions || []), word] });
    const was = s.counters;
    lay(s, countersFor(actors.get(id)));
    if (s.counters !== was) {
      report();
      await tween(ms * 1.5, (t) => (s.tray.position.y = (1 - thud(t)) * 0.9));
    }
  }

  //: Who is mid-walk. Outside `play`, because a live fight arrives a few events at a time.
  const walking = new Set();

  /** Act out some events. Resolves early, and false, if a `show` takes the board. */
  async function play(events) {
    const mine = turn;
    const ms = stepMs();
    if (!ms) return true;
    host.dataset.playing = "1";
    try {
      for (const ev of events) {
        if (mine !== turn) return false;
        const s = stands.get(ev.actor);
        const foe = stands.get(ev.target);
        const mark = foe || plates.get(ev.target); // a trap can be struck too
        const data = ev.data || {};
        // Whatever came before this one has been shown.
        reached(ev.seq - 1);
        // Somebody drew, dropped or put away what they hold. #2330.
        for (const [id, mini] of Object.entries(data.minis || {})) {
          if (!actors.has(id)) continue;
          actors.set(id, { ...actors.get(id), mini });
          if (stands.has(id)) dress(stands.get(id), actors.get(id));
          report();
        }
        switch (ev.kind) {
          case "turn_start":
            spot(ev.actor);
            turnTo(ev.actor);
            if (s) follow([s.root.position]);
            reached(ev.seq); // the line for it comes with the light
            await tween(ms * 1.5, () => {});
            break;
          case "door_moved": {
            const door = leaves.get((data.squares || []).map(String).sort().join(" "));
            if (!door) break;
            follow([squaresToWorld(data.squares)]);
            const from = door.shut ? 0 : 1;
            const to = data.shut ? 0 : 1;
            await tween(ms * 2, (t) => (data.broken ? door.swing(from, ease(t)) : door.swing(from + (to - from) * ease(t))));
            break;
          }
          case "move_start":
            walking.add(ev.actor);
            break;
          case "move_end":
            walking.delete(ev.actor);
            break;
          case "moved":
            if (s && data.from && data.to) {
              s.came = String(data.to);
              if (s.raised) {
                // Carried: the mount's own step brought them, and is told first, though
                // maybe in the batch before this one.
                if (stands.get(actors.get(ev.actor)?.rides)?.came === s.came) break;
                seat(s, null);
              }
              follow([squaresToWorld([data.to])]);
              if (data.leapt) {
                const whole = sameJump(events, ev);
                await leap(s, ev, whole.indexOf(ev) + 1, whole.length, ms);
              } else await step(s, ev, walking.has(ev.actor), ms);
              report();
            }
            break;
          case "attack_rolled":
            if (mark) {
              follow([s || mark, mark].map((one) => one.root.position));
              // A trap has no mini, so its die rolls up beside whoever it caught.
              const sum = `${data.total} vs ${String(data.vs).toUpperCase()} ${data.defence}`;
              await rollDice(s || mark, mark, ev.seq, 20, [data.natural], sum, data.natural === 20 ? "#ffd75e" : "#fff6e2", ms);
              if (mine !== turn) return false;
              if (s && s !== mark) await strike(s, mark, ms);
            }
            break;
          case "saving_throw":
            if (s) await rollDice(s, s, ev.seq, 20, [data.natural], data.saved ? "saved" : "not saved", data.saved ? "#8be58f" : "#ff9a8a", ms);
            break;
          case "attack_hit":
            if (foe) rock(foe, ms);
            if (mark && data.critical) say(mark, "critical!", "#ffd75e", ms);
            break;
          case "damage_rolled":
            if (mark && data.dice) {
              const { sides, rolled } = data.dice;
              await rollDice(s || mark, mark, ev.seq, sides, rolled, addsUp(rolled, data.amount), "#ff9a8a", ms);
            }
            break;
          case "attack_miss":
            if (mark) say(mark, "miss", "#e9e2d0", ms);
            await tween(ms, () => {});
            break;
          case "damage_taken":
            if (mark && data.amount) {
              // Why it did less is wide, and goes over the sum that lies beside the dice.
              if (data.less) say(mark, `-${data.amount}, ${data.less}`, "#ff6a5a", ms, 1);
              else say(mark, `-${data.amount}`, "#ff6a5a", ms);
              if (foe && data.hp !== undefined) setHealth(foe, data.hp);
              await tween(ms * 1.6, () => {});
            }
            break;
          case "healed":
            if (foe) {
              say(foe, `+${data.amount}`, "#8be58f", ms);
              if (data.hp !== undefined) setHealth(foe, data.hp);
              if (data.hp > 0 && foe.down) {
                fade(foe, false);
                await tipTo(foe, false, ms * 2);
              } else await tween(ms * 1.6, () => {});
            }
            break;
          case "bloodied":
            if (s && actors.has(ev.actor)) dress(s, { ...actors.get(ev.actor), bloodied: true });
            break;
          case "dropped":
            if (s) {
              lay(s, []);
              await tipTo(s, true, ms * 2.6);
              fade(s, true);
              report();
            }
            break;
          case "condition_applied":
            if (foe && !foe.still && data.condition === "prone") await tipTo(foe, true, ms * 2);
            else if (foe) await suffer(foe, ev.target, data.condition, ms);
            break;
          default:
            break;
        }
      }
      return mine === turn;
    } finally {
      delete host.dataset.playing;
    }
  }

  // ----------------------------------------------------------------- pointer

  const ray = new THREE.Raycaster();
  let drag = null;

  function pointRay(ev) {
    const r = renderer.domElement.getBoundingClientRect();
    ray.setFromCamera(
      new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, 1 - ((ev.clientY - r.top) / r.height) * 2),
      camera,
    );
  }

  function floorUnder(ev) {
    pointRay(ev);
    return ray.ray.intersectPlane(floor, new THREE.Vector3());
  }

  /** Where the ray meets the floor, or the ledge that stands before it, as a place on the map. */
  function meets() {
    const blocks = level.top ? ground.children.flatMap((o) => o.children).filter((o) => o.userData.raised) : [];
    const [hit] = ray.intersectObjects(blocks, false);
    if (!hit) return ray.ray.intersectPlane(floor, new THREE.Vector3());
    const inside = (k, sq) => Math.max(sq + 0.01, Math.min(sq + 0.99, k));
    const [x, z] = hit.object.userData.raised;
    return new THREE.Vector3(inside(hit.point.x, x), 0, inside(hit.point.z, z));
  }

  function doorLeaves() {
    const all = [];
    if (leaves.size) ground.traverse((o) => o.userData.thing?.kind === "door" && all.push(o));
    return all;
  }

  const lit = (squares) => (squares || []).some((sq) => clickable.has(sq.join()));

  /** How tall the square at `p` is drawn, in the units a ray is aimed with. */
  function drawnTall(p) {
    const [x, y] = worldToSquare(p.x, p.z);
    const mid = squaresToWorld([[x, y]]);
    const ys = [[-0.5, -0.5], [-0.5, 0.5], [0.5, -0.5], [0.5, 0.5]]
      .map(([a, b]) => new THREE.Vector3(mid.x + a, 0, mid.z + b).project(camera).y);
    return Math.max(...ys) - Math.min(...ys);
  }

  const onLines = () => ground.children.flatMap((o) => o.children).filter((o) => o.userData.thing?.line);

  /** The figure or shut door drawn at the ray, with whose or what it is. */
  function standsThere() {
    const hits = ray.intersectObjects([...[...stands.values()].map((s) => s.root), ...doorLeaves(), ...onLines(), ...grown.filter((l) => l.shut).map((l) => l.model)], true);
    const onPaper = (hit) => hit.object.userData.printed !== undefined && Math.abs(hit.uv.x - 0.5) <= 0.32;
    for (const hit of hits) {
      const { actor, thing } = hit.object.userData;
      // The card is wider than the figure printed on it.
      if (actor && hit.object.userData.printed !== undefined && Math.abs(hit.uv.x - 0.5) > 0.32) continue;
      if (actor) {
        // The mount's paper is clear above its back, and the rider shows through there.
        const up = onPaper(hit) && hit.uv.y > 0.6
          && hits.find((h) => onPaper(h) && actors.get(h.object.userData.actor)?.rides === actor);
        return { actor: actors.get(up ? up.object.userData.actor : actor) };
      }
      if (thing) return { thing };
    }
    return null;
  }

  /**
   * What is meant by pointing here. A square is pointed at in its upper part and in a strip
   * above it, `LIFT` of its height, since what stands on it is drawn there. #2454. A figure
   * counts where that finds nobody, or finds a square that is not lit when its own is.
   *
   * It leaves the ray on the floor that is meant, for `squareAt`.
   */
  function under(ev) {
    pointRay(ev);
    const figure = standsThere();
    const flat = meets();
    const r = renderer.domElement.getBoundingClientRect();
    // The front row has no row before it to give its lowest part to.
    if (flat) {
      pointRay({ clientX: ev.clientX, clientY: ev.clientY + (LIFT * drawnTall(flat) * r.height) / 2 });
      const low = meets();
      if (!low || !onBoard([worldToSquare(low.x, low.z)], size).length) pointRay(ev);
    }
    const p = meets();
    const key = p && worldToSquare(p.x, p.z).join();
    if (figure && lit((figure.actor || figure.thing).squares) && !clickable.has(key)) return figure;
    const actor = [...actors.values()].find((a) => (a.squares || []).some((sq) => sq.join() === key));
    // Two can share a square, a rider and its mount too: whichever figure is pointed at is meant.
    const theirs = figure?.actor && ((figure.actor.squares || []).some((sq) => sq.join() === key)
      || figure.actor.rides === actor?.id || actor?.rides === figure.actor.id);
    if (actor) return theirs ? { ...figure, sure: true } : { actor };
    // The edge round a trap, whose tile is smaller than its square, still means the trap.
    const thing = [...overlay.children, ...doorLeaves(), ...grown.map((l) => l.model)].map((o) => o.userData.thing)
      .find((o) => !o?.line && (o?.squares || []).some((sq) => sq.join() === key));
    // What stands in front is meant only where the square itself has nothing.
    if (figure && !thing && !clickable.has(key)) return figure;
    for (const hit of ray.intersectObjects([overlay], true)) {
      const { zone, thing } = hit.object.userData;
      if (zone) return { zone };
      if (thing) return { thing };
    }
    if (thing) return { thing };
    // A wall stands up in front of the floor behind it.
    const wall = ray.intersectObjects(ground.children, true).find((hit) => hit.object.userData.wall);
    const here = does.get(wall ? wall.object.userData.wall : key);
    return here ? { ground: here } : null;
  }

  const floor = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);

  /**
   * The square meant by pointing here, given what `under` found. Call it straight after,
   * since it reads the same ray.
   *
   * A lit square wins over an unlit one, so a mini in the way does not cover somewhere
   * you could go.
   */
  function squareAt(found) {
    const p = meets();
    const [behind] = p ? onBoard([worldToSquare(p.x, p.z)], size) : [];
    // A shut door stands up as well.
    const theirs = found?.actor?.squares || (found?.thing?.shut && found.thing.squares) || [];
    const can = theirs.filter((sq) => clickable.has(sq.join()));
    if (can.length) return nearestSquare(can, p.x, p.z);
    if (behind && clickable.has(behind.join())) return behind;
    return theirs.length ? nearestSquare(theirs, p.x, p.z) : behind || null;
  }

  function pointAt(square, found) {
    const was = host.dataset.over || "";
    const now = square ? square.join() : "";
    host.dataset.over = now;
    cursor.visible = Boolean(square) && host.classList.contains("aiming");
    if (square) {
      const { x, z } = squaresToWorld([square]);
      cursor.position.set(x, 0.074 + level.at(x, z), z);
    }
    if (now !== was) draw();
    if (onPoint) onPoint(square, found?.sure ? found.actor.id : null);
  }

  host.addEventListener("pointerdown", (ev) => {
    if (ev.target !== renderer.domElement || ev.button > 0) return;
    drag = { x: ev.clientX, y: ev.clientY, from: [ev.clientX, ev.clientY], moved: false };
    renderer.domElement.setPointerCapture(ev.pointerId);
  });
  host.addEventListener("pointermove", (ev) => {
    if (!drag) {
      const on = ev.target === renderer.domElement;
      const found = on ? under(ev) : null;
      onHover(found, ev);
      pointAt(on ? squareAt(found) : null, found);
      return;
    }
    if (!drag.moved && Math.hypot(ev.clientX - drag.from[0], ev.clientY - drag.from[1]) < DRAG) return;
    drag.moved = true;
    untouched = false;
    onHover(null, ev);
    pointAt(null);
    const far = camera.position.distanceTo(new THREE.Vector3(view.panX, 0, view.panZ).add(view.middle));
    const per = (2 * far * Math.tan((LENS * Math.PI) / 360)) / host.clientHeight;
    const right = -(ev.clientX - drag.x) * per;
    const back = (-(ev.clientY - drag.y) * per) / Math.sin(TILT);
    view.panX += right * Math.cos(view.yaw) + back * Math.sin(view.yaw);
    view.panZ += -right * Math.sin(view.yaw) + back * Math.cos(view.yaw);
    Object.assign(drag, { x: ev.clientX, y: ev.clientY });
    aim();
  });
  host.addEventListener("pointerup", (ev) => {
    const clicked = drag && !drag.moved;
    drag = null;
    if (!clicked || !onPick) return;
    const found = under(ev);
    const square = squareAt(found);
    if (square) onPick(square, found?.sure ? found.actor.id : null);
  });
  host.addEventListener("pointercancel", () => (drag = null));
  host.addEventListener("pointerleave", (ev) => {
    onHover(null, ev);
    pointAt(null);
  });
  host.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      sliding += 1;
      untouched = false;
      const was = floorUnder(ev);
      view.zoom = Math.max(0.7, Math.min(4, view.zoom * Math.exp(-ev.deltaY * 0.0012)));
      if (view.zoom <= 1) Object.assign(view, { panX: 0, panZ: 0 });
      aim();
      // What was under the pointer stays there.
      const now = view.zoom > 1 && was && floorUnder(ev);
      if (!now) return;
      view.panX += was.x - now.x;
      view.panZ += was.z - now.z;
      aim();
    },
    { passive: false },
  );

  return { show, play, light, peek, rotate, recentre };
}
