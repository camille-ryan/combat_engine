/**
 * Paper minis: a creature's picture, painted from a recipe.
 *
 * The server sends the recipe (`ActorDTO.mini`): an outline, a head, and the armour and
 * weapons really carried. A picture is layers painted back to front in one fixed frame,
 * and the white cut edge goes round the finished stack, so the parts read as one piece
 * of card.
 *
 * Colours are drawn from a seed until a player can choose them.
 *
 * No Three.js here: this file only makes canvases.
 */

/** Figures are drawn round x = 128 with their feet on `FOOT`. */
const FOOT = 296;
/** Room round that for the longest reach: a big hammer to the side, a pole held high. */
const PAD = 88;
const TOP = 58;
const W = 256 + PAD * 2;
const H = 320 + TOP;
/** Drawn at this many canvas pixels per unit. */
const SHARP = 2;
/** How wide the white border is, in frame units. */
const EDGE = 7;
const INK = "#241c1a";

export const MINI_ASPECT = W / H;
/** The paper's height for a figure one unit tall. The rest is room over its head. */
export const MINI_HEIGHT = H / 336;

/** A steady number from a word, so the same creature always looks the same. */
export function seedOf(text) {
  let h = 2166136261;
  for (const ch of String(text)) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return h >>> 0;
}

/** A small seeded generator (mulberry32). */
export function dice(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ----------------------------------------------------------------- recipes

const HAIR = ["#2b211d", "#5b3620", "#a5602a", "#d9b25a", "#8d8d92", "#7b2b22"];
const CLOTH = ["#3f6fa3", "#8c3b3b", "#4d7a4a", "#6d4b8f", "#b3812f", "#2f7f7d"];
const FUR = ["#7a5a3c", "#5d5a5a", "#a57c4a", "#463a36", "#8a8273"];
const SCALE = ["#5f7d45", "#7d7a3e", "#3f6e62", "#86603c"];
const PEOPLE = ["#f0c9a0", "#d9a273", "#b97a4c", "#8a5636", "#5e3a26"];

/** Skin, by the kind of head. */
const SKIN = {
  goblin: ["#8f9a55", "#b0803f", "#a3602f"],
  orc: ["#7d8a5c", "#8a8f86", "#6d7a68"],
  ogre: ["#a88a5c", "#8d9a72", "#b07d5a"],
  dog: FUR,
  cat: ["#c08a45", "#8a8273", "#d0a860"],
  rat: ["#7d6f66", "#5d5450"],
  bull: ["#6d4a32", "#4a3730"],
  horned: ["#b5473a", "#8c3148", "#c2683a"],
  lizard: SCALE,
  snake: SCALE,
  fish: ["#5f8f94", "#7a94a8", "#6f9a7c"],
  frog: ["#6f9a4a", "#4f7f6a"],
  bird: ["#5a5148", "#3b3b45", "#a5793f"],
  insect: ["#7a6a35", "#4f4a3a"],
  squid: ["#8d6f9e", "#6f7fa0"],
  skull: ["#ddd6bd"],
  corpse: ["#8f9c80", "#9a9284"],
  pale: ["#d8d5dc"],
  mask: ["#4a4650"],
  stone: ["#8d9096", "#97897a"],
  plant: ["#6f8f4a", "#8a7a45"],
};

/** `Two Words 3` -> `TW`. */
function letters(label) {
  const words = String(label || "?").match(/[A-Za-z]+/g) || ["?"];
  return words.map((w) => w[0].toUpperCase()).join("").slice(0, 3);
}

/** The skin a power gives for now. */
const COATS = {
  ice: "#bfe0f0", fire: "#ef7a22", storm: "#8d9fcb", sand: "#d9b878",
  stone: "#8d9096", bark: "#7a5a3a", leaf: "#7f9f5a", mist: "#c3ccd4",
  shadow: "#4a4160", blood: "#a8433f", silver: "#b9c4cf", hell: "#a83a2c", spirit: "#5aa9e6", scales: "#4f6f4a", shark: "#7f93a3",
};

const BRASSY = ["#c79a4b", "#b98a52"];

/** The main colour of a creature that is not dressed. */
const COAT = {
  ape: FUR, wolf: FUR, bear: FUR, boar: FUR, horse: FUR, deer: FUR, bull: FUR, rat: FUR,
  cat: SKIN.cat, bat: ["#4a3d44", "#5a4636"], bird: SKIN.bird, "winged-beast": SKIN.cat,
  lizard: SCALE, raptor: SCALE, snake: SCALE, turtle: SCALE, hydra: SCALE, frog: SKIN.frog,
  dragon: CLOTH, drake: SCALE, fish: SKIN.fish, squid: SKIN.squid, worm: ["#a8746a", "#8a6f86"],
  spider: ["#4b4650", "#6a4a35"], scorpion: ["#7a4a2c", "#3f3a40"], insect: ["#4f5f3a", "#6a3f2c", "#3a4a5a"],
  crab: ["#b5583a", "#5f7f94"], eyeball: ["#9a6f86", "#7f8f5a"], ooze: ["#6f9a4a", "#b3812f", "#4f8f8d"],
  swarm: ["#4b4650", "#5a4636"], tree: ["#6d5236"], vine: ["#4c7440"], mushroom: ["#b5583a", "#8d6f9e"],
  flame: ["#ef7a22"], whirl: ["#a9bccb"], cloud: ["#c3ccd4"], wave: ["#4a90b8"], rock: ["#8a8078"], object: ["#8a8f98"],
  "cog-ball": BRASSY, "cog-box": BRASSY, "cog-wedge": BRASSY, "cog-star": BRASSY,
};

/** Colours a creature may have in its name: its hide, and its wings or crest. */
const NAMED = {
  white: ["#e6ebee", "#a9c3d4"], black: ["#35333d", "#5b4a66"], red: ["#b3352b", "#7a2420"],
  blue: ["#3f6fb5", "#2b4a80"], green: ["#4f8f45", "#33632f"], brown: ["#8a6238", "#5f4326"],
  gray: ["#8b9097", "#62676e"], grey: ["#8b9097", "#62676e"], gold: ["#d4a62e", "#a5781c"],
  golden: ["#d4a62e", "#a5781c"], silver: ["#bcc5cf", "#8793a1"], copper: ["#b8693a", "#4f8f7a"],
  bronze: ["#9c7434", "#5f7a4a"], brass: ["#c9a35a", "#8f6a2e"], purple: ["#77509a", "#4f3470"],
};
const HUE = new RegExp(`\\b(${Object.keys(NAMED).join("|")})(scale)?\\b`, "i");

/**
 * What the name says of a monster's colour, or nothing. Of somebody dressed it may mean
 * their clothes, their hair or their mood, so there only one named for its scales counts.
 */
function hueOf(label, shape) {
  const [, word, scale] = HUE.exec(label) || [];
  if (!word || (shape === "person" && !scale)) return {};
  const [hide, wings] = NAMED[word.toLowerCase()];
  return shape === "person" ? { skin: hide } : { skin: hide, cloth: hide, trim: wings };
}

/** A monster stands the way it fights. Heroes keep the plain stance their looks are picked in. */
function poseOf({ role, mini }, hero) {
  if (hero) return "";
  return mini.head === "corpse" ? "shamble" : POSES[role] ? role : "";
}

/**
 * The server's recipe with its colours filled in. When nobody knows the shape it is a
 * lettered counter instead: that is honest, and a wrong picture is not.
 */
export function recipeFor(actor, beast) {
  const beasts = actor.mini?.beasts || [];
  const animal = beasts.includes(beast) ? beast : "wolf";
  const mini = actor.mini?.shape === "beast" ? { ...actor.mini, shape: animal } : actor.mini;
  if (!mini || !DRAW[mini.shape]) return { letters: letters(actor.label), side: actor.side };
  // By label and not id, less its number: three of one monster look like a set.
  // The side they came in on, which is in the id. One who changes sides keeps their clothes.
  const hero = /^n?pc_/.test(actor.id) ? actor.id.startsWith("pc") : actor.side === "pc";
  const roll = dice(seedOf(hero ? actor.id + actor.label : String(actor.label).replace(/\s*\d+$/, "")));
  const pick = (list) => list[Math.floor(roll() * list.length)];
  return {
    ...mini,
    pose: poseOf(actor, hero),
    role: actor.role,
    hair: pick(HAIR),
    cloth: pick(CLOTH),
    trim: pick(CLOTH),
    style: Math.floor(roll() * 3),
    beard: mini.head === "dwarf" || (mini.head === "human" && roll() < 0.3),
    skin: pick(COAT[mini.shape] || SKIN[mini.head] || PEOPLE),
    ...(hero ? {} : hueOf(String(actor.label), mini.shape)),
    ...(mini.coat ? { skin: COATS[mini.coat] } : {}),
    ...(beasts.length ? { beast: animal } : {}),
  };
}

/** Every look a player may pick for a hero, the rolled ones and a few more. */
export function choicesFor(mini) {
  const beast = mini.beasts || [];
  // Nothing but which animal shows on one who is an animal now.
  if (mini.shape !== "person") return { skin: [], hair: [], cloth: [], trim: [], style: [], beard: [], beast };
  const hairy = hasHair(mini.head);
  const cloths = [...CLOTH, "#33323c", "#ddd6c4"];
  // A cloak, a shield, a hood or a crest: nothing else on a hero is in this colour.
  const trimmed = mini.cloak || mini.shield || mini.armour === "leather" || !hairy;
  return {
    skin: mini.coat ? [] : SKIN[mini.head] || PEOPLE,
    hair: hairy ? [...HAIR, "#ece7da", "#3f78b5", "#3f8f5f", "#b0508f"] : [],
    cloth: cloths,
    trim: trimmed ? cloths : [],
    style: hairy ? [0, 1, 2] : [],
    beard: hairy ? [true, false] : [],
    beast,
  };
}

// ----------------------------------------------------------------- drawing

/** A pen with the house line: flat fill, dark ink round it. */
function pen(c) {
  c.lineJoin = "round";
  c.lineCap = "round";
  const finish = (fill, width) => {
    if (fill) {
      c.fillStyle = fill;
      c.fill();
    }
    if (width) {
      c.strokeStyle = INK;
      c.lineWidth = width;
      c.stroke();
    }
  };
  return {
    c,
    /** A closed outline through points; `soft` rounds the corners. */
    poly(fill, points, { soft = 6, line = 4 } = {}) {
      const n = points.length;
      const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      c.beginPath();
      c.moveTo(...mid(points[n - 1], points[0]));
      for (let i = 0; i < n; i++) c.arcTo(...points[i], ...mid(points[i], points[(i + 1) % n]), soft);
      c.closePath();
      finish(fill, line);
    },
    oval(fill, x, y, rx, ry = rx, { line = 4, turn = 0 } = {}) {
      c.beginPath();
      c.ellipse(x, y, rx, ry, turn, 0, Math.PI * 2);
      finish(fill, line);
    },
    /** A thick inked limb or shaft: ink first, colour on top. */
    limb(fill, points, width) {
      c.beginPath();
      c.moveTo(...points[0]);
      if (points.length === 3) c.quadraticCurveTo(...points[1], ...points[2]);
      else for (const p of points.slice(1)) c.lineTo(...p);
      c.strokeStyle = INK;
      c.lineWidth = width + 7;
      c.stroke();
      c.strokeStyle = fill;
      c.lineWidth = width;
      c.stroke();
    },
    /** A curved inked shaft: end, pull, end. */
    bend(fill, [a, b, d], width) {
      for (const [colour, w] of [[INK, width + 7], [fill, width]]) {
        c.beginPath();
        c.moveTo(...a);
        c.quadraticCurveTo(...b, ...d);
        c.strokeStyle = colour;
        c.lineWidth = w;
        c.stroke();
      }
    },
    line(points, width = 3, colour = INK) {
      c.beginPath();
      c.moveTo(...points[0]);
      for (const p of points.slice(1)) c.lineTo(...p);
      c.strokeStyle = colour;
      c.lineWidth = width;
      c.stroke();
    },
  };
}

const STEEL = "#c3c9d1";
const WOOD = "#8a5a33";
const METAL = { plate: "#b4bcc8", scale: "#98a3ad", chain: "#a3a8ae" };

const BRASS = "#c79a3b";

/** Each is drawn with the grip at the origin and the business end up. */
const WEAPONS = {
  sword(p) {
    p.poly(STEEL, [[-7, -14], [-6, -92], [0, -108], [7, -92], [7, -14]], { soft: 2 });
    p.line([[0, -20], [0, -88]], 2, "#8d959f");
    p.poly(BRASS, [[-19, -16], [19, -16], [19, -7], [-19, -7]], { soft: 3 });
    p.limb(WOOD, [[0, -4], [0, 12]], 5);
  },
  greatsword(p) {
    p.poly(STEEL, [[-10, -14], [-9, -120], [0, -140], [10, -120], [10, -14]], { soft: 2 });
    p.line([[0, -20], [0, -114]], 3, "#8d959f");
    p.poly(BRASS, [[-27, -18], [27, -18], [27, -7], [-27, -7]], { soft: 3 });
    p.limb(WOOD, [[0, -4], [0, 34]], 6);
  },
  dagger(p) {
    p.poly(STEEL, [[-6, -10], [-5, -46], [0, -60], [6, -46], [6, -10]], { soft: 2 });
    p.poly(BRASS, [[-13, -12], [13, -12], [13, -5], [-13, -5]], { soft: 2 });
  },
  axe(p) {
    p.limb(WOOD, [[0, 30], [0, -80]], 7);
    p.poly(STEEL, [[2, -84], [28, -98], [40, -70], [28, -40], [2, -56]], { soft: 8 });
  },
  greataxe(p) {
    p.limb(WOOD, [[0, 60], [0, -104]], 8);
    for (const d of [-1, 1]) p.poly(STEEL, [[2 * d, -104], [32 * d, -122], [46 * d, -86], [32 * d, -48], [2 * d, -66]], { soft: 8 });
  },
  hammer(p) {
    p.limb(WOOD, [[0, 26], [0, -70]], 7);
    p.poly(STEEL, [[-26, -92], [26, -92], [26, -60], [-26, -60]], { soft: 4 });
  },
  maul(p) {
    p.limb(WOOD, [[0, 60], [0, -90]], 8);
    p.poly(STEEL, [[-38, -124], [38, -124], [38, -82], [-38, -82]], { soft: 5 });
  },
  mace(p) {
    p.limb(WOOD, [[0, 24], [0, -56]], 7);
    p.oval(STEEL, 0, -70, 19);
    p.line([[-12, -70], [12, -70]], 3);
    p.line([[0, -84], [0, -57]], 3);
  },
  pick(p) {
    p.limb(WOOD, [[0, 28], [0, -76]], 7);
    p.poly(STEEL, [[-10, -88], [10, -88], [46, -62], [8, -68], [-22, -72]], { soft: 3 });
  },
  flail(p) {
    p.limb(WOOD, [[0, 26], [0, -58]], 7);
    p.line([[0, -60], [14, -80], [30, -72]], 4);
    p.oval(STEEL, 38, -58, 15);
    for (const [x, y] of [[38, -78], [58, -58], [38, -38]]) p.line([[38 + (x - 38) * 0.7, -58 + (y + 58) * 0.7], [x, y]], 5);
  },
  chain(p) {
    for (let i = 0; i < 9; i++) p.oval(null, 4 + Math.sin(i * 0.8) * 22, 26 - i * 14, 8, 5, { line: 4, turn: i });
    p.poly(STEEL, [[-6, -106], [10, -140], [26, -104], [10, -96]], { soft: 2 });
  },
  net(p) {
    p.poly("#cdbb9055", [[-26, -30], [34, -44], [44, 34], [-10, 52]], { soft: 14, line: 3 });
    for (const i of [-14, 2, 18]) {
      p.line([[i, -36], [i + 12, 42]], 2);
      p.line([[-22, i], [40, i - 10]], 2);
    }
  },
  spear(p) {
    p.limb(WOOD, [[0, 92], [0, -108]], 6);
    p.poly(STEEL, [[-10, -104], [0, -142], [10, -104], [0, -94]], { soft: 2 });
  },
  polearm(p) {
    p.limb(WOOD, [[0, 96], [0, -108]], 6);
    p.poly(STEEL, [[-6, -92], [2, -150], [26, -118], [16, -84]], { soft: 5 });
  },
  staff(p) {
    p.limb(WOOD, [[0, 96], [0, -92]], 7);
    p.oval("#7fd4e8", 0, -106, 15);
    p.oval("#e6fbff", -5, -111, 4, 4, { line: 0 });
  },
  quarterstaff(p) {
    p.limb(WOOD, [[0, 96], [0, -110]], 8);
    for (const y of [-98, 84]) p.line([[-4, y], [4, y]], 6, BRASS);
  },
  bow(p) {
    p.line([[-10, -78], [-10, 78]], 2.5);
    p.bend(WOOD, [[-10, -78], [38, 0], [-10, 78]], 6);
  },
  crossbow(p) {
    p.c.rotate(1.1);
    p.limb(WOOD, [[0, 26], [0, -46]], 10);
    p.bend(STEEL, [[-40, -24], [0, -62], [40, -24]], 6);
    p.line([[-40, -24], [40, -24]], 2);
  },
  sling(p) {
    p.bend(WOOD, [[0, 0], [30, 30], [8, 58]], 3);
    p.oval("#8a8078", 8, 62, 9);
  },
  garrote(p) {
    p.bend("#8d959f", [[0, 0], [-34, 34], [-9, 25]], 2);
    p.limb(WOOD, [[-7, -9], [7, 5]], 6);
    p.limb(WOOD, [[-18, 16], [-4, 32]], 6);
  },
  whip(p) {
    p.bend("#5b3a26", [[0, 4], [60, -110], [66, -20]], 5);
    p.bend("#5b3a26", [[66, -20], [66, 30], [40, 10]], 3);
  },
  blowgun(p) {
    p.c.rotate(-0.9);
    p.limb("#b59a5a", [[0, 14], [0, -90]], 7);
  },
  wand(p) {
    p.limb(WOOD, [[0, 10], [0, -44]], 5);
    p.oval("#ffe28a", 0, -50, 7);
  },
  rod(p) {
    p.limb("#6d5a7a", [[0, 14], [0, -50]], 8);
    p.poly("#b06fd0", [[-10, -52], [0, -76], [10, -52], [0, -42]], { soft: 1 });
  },
  orb(p) {
    p.oval("#6fb8e8", 0, -24, 21);
    p.oval("#e6fbff", -7, -31, 6, 5, { line: 0 });
  },
  tome(p) {
    p.poly("#7a3b2c", [[-24, -44], [22, -50], [26, 0], [-20, 6]], { soft: 3 });
    p.poly("#f3ead2", [[-16, -38], [16, -42], [19, -8], [-13, -4]], { soft: 2, line: 2 });
  },
  "holy-symbol"(p) {
    p.line([[0, 0], [0, -20]], 4);
    p.oval(BRASS, 0, -38, 19);
    p.poly("#fff3c4", [[0, -52], [5, -42], [15, -38], [5, -34], [0, -24], [-5, -34], [-15, -38], [-5, -42]], { soft: 1, line: 2 });
  },
  totem(p) {
    p.limb(WOOD, [[0, 26], [0, -48]], 7);
    p.oval("#ddd6bd", 0, -62, 15, 17);
    p.oval(INK, -5, -64, 3.5, 4, { line: 0 });
    p.oval(INK, 6, -64, 3.5, 4, { line: 0 });
  },
};

const GROUP = {
  "heavy blade": ["sword", "greatsword"],
  "light blade": ["dagger", "dagger"],
  axe: ["axe", "greataxe"],
  hammer: ["hammer", "maul"],
  mace: ["mace", "maul"],
  pick: ["pick", "pick"],
  flail: ["flail", "flail"],
  spear: ["spear", "spear"],
  polearm: ["polearm", "polearm"],
  staff: ["quarterstaff", "quarterstaff"],
  bow: ["bow", "bow"],
  crossbow: ["crossbow", "crossbow"],
  sling: ["sling", "sling"],
  whip: ["whip", "whip"],
  blowgun: ["blowgun", "blowgun"],
};

/** Weapons whose own look is not their group's. */
const OWN = {
  garrote: "garrote",
  "double-sword": "greatsword",
  "short-sword": "sword",
  rapier: "sword",
  "spiked-chain": "chain",
  net: "net",
  longspear: "spear",
  greatspear: "spear",
  glaive: "polearm",
  halberd: "polearm",
  greatclub: "maul",
  morningstar: "mace",
};

/** The drawing for one weapon: its own, then its group's, then nothing in the hand. */
function weaponArt(w) {
  if (!w) return null;
  const two = /two|double/.test(w.hands || "");
  return WEAPONS[OWN[w.slug]] || WEAPONS[w.group === "implement" ? w.slug : ""] || WEAPONS[(GROUP[w.group] || [])[two ? 1 : 0]] || null;
}

/**
 * How somebody stands, by what they are for in a fight. `lean` tips them forward from the
 * hips, `hand` and `off` are the two fists with an elbow each, `turn` tips the weapon, and
 * `legs` is a knee and a foot each, back then front. `head` is moved, tipped and scaled.
 * `sink` lowers the hips onto bent knees, and `low` squashes the whole figure.
 */
const PLAIN = { lean: 0, broad: 0, hand: [190, 176], elbow: [178, 150], turn: 0.3, off: [90, 188], offElbow: [78, 158], head: [0, 0, 0, 1], legs: null, low: 1, sink: 0 };
const POSES = {
  brute: { lean: 0.07, broad: 13, hand: [184, 108], elbow: [204, 146], turn: 0.3, off: [60, 206], offElbow: [48, 160], head: [6, 12, 0, 0.9], legs: [[86, 240], [84, 280], [172, 240], [168, 280]] },
  skirmisher: { lean: 0.2, hand: [186, 180], elbow: [172, 166], turn: 0.85, off: [62, 164], offElbow: [74, 172], head: [2, 2, -0.12, 1], legs: [[92, 236], [58, 280], [176, 226], [168, 280]], low: 0.95 },
  artillery: { lean: -0.07, hand: [206, 150], elbow: [184, 142], turn: 0.12, off: [84, 150], offElbow: [62, 160], legs: [[100, 240], [88, 280], [156, 240], [172, 280]] },
  controller: { lean: -0.03, hand: [204, 104], elbow: [192, 138], turn: 0.16, off: [50, 134], offElbow: [66, 164] },
  // Down on one hand, with the blade held ready.
  lurker: { lean: 0.62, hand: [204, 116], elbow: [184, 150], turn: 0.1, off: [222, 194], offElbow: [164, 172], head: [8, 8, -0.5, 1], legs: [[84, 246], [48, 280], [172, 236], [148, 280]], low: 0.9, sink: 36 },
  shamble: { lean: 0.15, hand: [208, 146], elbow: [182, 140], turn: 0.5, off: [196, 172], offElbow: [150, 170], head: [6, 4, 0.24, 1], legs: [[104, 240], [74, 280], [150, 236], [160, 280]] },
};
/** The walking dead all reach and lurch, each in its own way. Laid over `shamble`, for empty hands. */
const DEAD = {
  artillery: { lean: -0.12, hand: [206, 70], elbow: [212, 118], off: [196, 160], offElbow: [160, 172], head: [4, 2, 0.12, 1], legs: [[96, 240], [78, 280], [158, 238], [176, 280]] },
  brute: { lean: 0.1, hand: [218, 70], elbow: [214, 116], off: [52, 74], offElbow: [48, 122], head: [8, 14, 0.2, 0.92], legs: [[86, 240], [80, 280], [172, 240], [170, 280]] },
  skirmisher: { lean: 0.3, legs: [[88, 226], [44, 276], [180, 224], [172, 280]], low: 0.96 },
  controller: { lean: 0.04, hand: [208, 112], elbow: [190, 144], off: [92, 206], offElbow: [82, 166], head: [4, 4, 0.34, 1], legs: [[108, 240], [98, 280], [146, 240], [156, 280]] },
  lurker: { lean: 0.78, hand: [252, 198], elbow: [206, 150], turn: 0.3, off: [234, 220], offElbow: [160, 190], head: [6, 6, -0.6, 1], legs: [[86, 256], [40, 278], [128, 268], [84, 282]], low: 0.74 },
};
/** The colour of what is thrown or cast, and of its bright middle. */
const ELEMENT = {
  acid: ["#7fae2e", "#d6f07a"], cold: ["#5fa9d6", "#e2f5ff"], fire: ["#e8671f", "#ffd35a"], force: ["#8a7be0", "#e4deff"],
  lightning: ["#4f86e8", "#f4f7c0"], necrotic: ["#3f5a35", "#a4d65e"], poison: ["#5f8f2e", "#c7e86a"], psychic: ["#b04fa0", "#f7c3ee"],
  radiant: ["#e8b93a", "#fff6d0"], thunder: ["#5b6f96", "#d5e2f5"], plain: ["#a8987c", "#f2e8d0"],
};
/** What an empty hand is about to let go of: a dripping lump, or a light around the fingers. */
const glow = (p, [edge, core], [x, y]) => {
  const c = p.c;
  const light = c.createRadialGradient(x, y - 6, 4, x, y - 6, 46);
  light.addColorStop(0, core);
  light.addColorStop(0.45, `${edge}cc`);
  light.addColorStop(1, `${edge}00`);
  c.fillStyle = light;
  c.fillRect(x - 48, y - 54, 96, 96);
  for (let i = 0; i < 7; i++) {
    const a = (i / 7) * Math.PI * 2 + 0.4;
    p.line([[x + 24 * Math.cos(a), y - 6 + 24 * Math.sin(a)], [x + 37 * Math.cos(a), y - 6 + 37 * Math.sin(a)]], 5, core);
  }
  p.oval(core, x, y - 6, 13, 13, { line: 3 });
};
const lump = (p, [edge, core], [x, y]) => {
  p.poly(edge, [[x - 25, y - 10], [x - 16, y - 34], [x + 8, y - 40], [x + 26, y - 24], [x + 24, y - 4], [x + 6, y + 6], [x - 14, y + 4]], { soft: 9, line: 4 });
  for (const [dx, dy, r] of [[-7, -23, 5], [9, -15, 4], [6, -30, 3]]) p.oval(core, x + dx, y + dy, r, r, { line: 0 });
  for (const [dx, dy, r] of [[25, 14, 5], [-23, 14, 4], [29, 31, 3]]) p.oval(edge, x + dx, y + dy, r, r * 1.5, { line: 2.5 });
};
const THROWN = {
  artillery: (p, colour, m, at) => (m.pose === "shamble" && m.shape === "person" ? lump : glow)(p, colour, at),
  controller: (p, colour, m, at) => glow(p, colour, at),
};
/** Long things stay near upright, or they leave the card. */
const LONGEST_TIP = 0.42;

/**
 * Anybody with arms. `lower` is what they stand on: legs, a robe, a ghost's tail, coils,
 * or a horse. Everything above the belt is the same drawing, so gear fits all of them.
 */
function person(p, m, lower) {
  const c = p.c;
  const armour = m.armour;
  const robe = armour === "cloth";
  const metal = METAL[armour];
  const blocky = m.shape === "golem";
  const bones = m.head === "skull";
  const big = m.head === "ogre" || m.head === "bull";
  const cover = metal || (armour === "leather" ? "#8b5e3a" : armour === "hide" ? "#9c8052" : m.cloth);
  const pose = { ...PLAIN, ...POSES[m.pose], ...(m.pose === "shamble" && !m.shield && !m.held?.length ? DEAD[m.role] : null) };
  if (m.pose === "shamble" && m.role === "brute") pose.broad = POSES.brute.broad;
  // No knees to go down on, under a robe or on a ghost, so those only stoop.
  if (pose.sink && (robe || lower === "ghost")) Object.assign(pose, { sink: 0, lean: 0.4, low: 0.82, off: [96, 200], offElbow: [74, 172] });
  // A shield arm cannot reach out in front as well.
  if (m.pose === "shamble" && m.shield) Object.assign(pose, { hand: [178, 172], turn: 0.35, off: PLAIN.off, offElbow: PLAIN.offElbow });
  const wide = (blocky ? 16 : big ? 12 : armour === "plate" ? 6 : m.head === "orc" || m.head === "dwarf" ? 7 : 0) + pose.broad;
  const L = 98 - wide;
  const R = 156 + wide;
  const sleeve = metal || (robe || !armour ? (bones ? m.skin : m.cloth) : cover);
  const thin = bones ? 9 : 17 + wide / 2;
  const spread = (wide - pose.broad) / 2;
  const hand = [pose.hand[0] + spread, pose.hand[1]];
  const off = [pose.off[0] - (pose.off[0] > 128 ? 0 : spread * 2), pose.off[1]];
  lower ||= robe ? "robe" : "legs";
  // Hips stay put and the rest tips over them. A robe has no hips, so it tips from the hem.
  const tip = (draw) => {
    c.save();
    if (lower === "robe") c.transform(1, 0, -pose.lean * 0.7, 1, pose.lean * 0.7 * FOOT, 0);
    else {
      c.translate(128, 204 + pose.sink);
      c.rotate(pose.lean);
      c.translate(-128, -204);
    }
    draw();
    c.restore();
  };

  c.save();
  if (m.head === "dwarf" || m.head === "small") {
    c.translate(128, FOOT);
    c.scale(m.head === "dwarf" ? 1.06 : 0.94, m.head === "dwarf" ? 0.84 : 0.92);
    c.translate(-128, -FOOT);
  }
  if (pose.low !== 1) {
    c.translate(0, FOOT * (1 - pose.low));
    c.scale(1, pose.low);
  }

  const [main, second] = m.held || [];
  const mainArt = weaponArt(main);
  const twoHands = mainArt && /two|double/.test(main.hands || "") && !m.shield;
  const offArt = !m.shield && !twoHands ? weaponArt(second) : null;

  // On the back: the first thing put away.
  const slung = (m.stowed || []).map(weaponArt).find(Boolean);
  const reaching = !m.shield && !twoHands && pose.off[0] > 128;
  const offArm = () => p.limb(sleeve, [[L + 6, 132], [pose.offElbow[0] - (reaching ? 0 : wide - pose.broad), pose.offElbow[1]], off], thin);
  tip(() => {
    if (slung) {
      c.save();
      c.translate(150, 158);
      c.rotate(-0.62);
      c.scale(0.8, 0.8);
      slung(p);
      c.restore();
    }
    if (m.head === "horned") p.limb(m.skin, [[112, 226], [44, 262], [52, 204]], 8);
    if (m.head === "lizard" || m.head === "rat") p.bend(m.skin, [[112, 222], [66, 292], [26, 262]], m.head === "rat" ? 5 : 13);
    if (m.head === "bird" || m.head === "winged") for (const d of [0, 14]) p.poly(m.head === "winged" ? "#a5793f" : m.skin, [[104, 122], [40 - d, 104 + d], [26 + d, 176 + d], [58, 214], [100, 190]], { soft: 8 });
    if (m.cloak) p.poly(m.trim, [[L + 6, 116], [R - 6, 116], [R + 14, 268], [128, 256], [L - 24, 270]], { soft: 12 });

    if (!twoHands && !reaching) offArm();
  });

  const lowerBody = () => LOWER[lower](p, m, { L, R, wide, metal, armour, bones, blocky, legs: pose.legs, sink: pose.sink });
  if (lower === "robe") tip(lowerBody);
  else lowerBody();
  tip(() => {
    if (lower !== "robe") {
      p.poly(blocky ? m.skin : cover, [[L, 118], [R, 118], [R - 6, 216], [L + 6, 216]], { soft: blocky ? 4 : 12 });
    }

    if (bones && !metal && !robe) {
      for (const y of [138, 154, 170]) p.line([[L + 12, y], [R - 12, y]], 5, m.skin);
    } else if (blocky) {
      p.line([[L + 8, 150], [128, 162], [R - 8, 150]], 3);
      p.oval("#ffcf5a", 128, 138, 7, 7, { line: 3 });
    } else if (armour === "scale") {
      for (let y = 136; y < 204; y += 15) {
        for (let x = L + 14 + (y % 2) * 8; x < R - 8; x += 16) {
          c.beginPath();
          c.arc(x, y, 8, 0, Math.PI);
          c.strokeStyle = INK;
          c.lineWidth = 2;
          c.stroke();
        }
      }
    } else if (armour === "chain") {
      p.poly(m.cloth, [[114, 128], [144, 128], [146, 232], [112, 232]], { soft: 4, line: 3 });
    } else if (armour === "plate") {
      p.line([[128, 128], [128, 200]], 3);
      p.line([[L + 10, 172], [128, 184], [R - 10, 172]], 3);
    } else if (armour === "leather") {
      p.line([[L + 8, 130], [R - 10, 196]], 8);
      p.line([[L + 8, 130], [R - 10, 196]], 4, "#c08b55");
    } else if (armour === "hide") {
      p.poly("#c9b48a", [[L - 6, 114], [R + 6, 114], [R - 4, 138], [140, 130], [126, 144], [112, 130], [L + 2, 138]], { soft: 4 });
    }
    if (m.pose === "shamble" && !metal && lower !== "ghost") {
      // Clothes gone to rags, with the ribs showing where they gave out.
      const hem = [];
      for (let i = 0; i <= 6; i++) hem.push([R - 2 - ((R - L - 4) * i) / 6, i % 2 ? 214 : 236 - (i % 4) * 4]);
      p.poly(robe || !armour ? m.cloth : cover, [[L + 5, 200], [R - 5, 200], ...hem], { soft: 1, line: 3 });
      p.poly("#4b2a2a", [[L + 14, 150], [L + 34, 146], [L + 40, 166], [L + 32, 184], [L + 16, 178]], { soft: 3, line: 3 });
      for (const y of [156, 165, 174]) p.line([[L + 18, y], [L + 35, y - 2]], 4, "#e6dfc6");
    }
    if (!blocky && lower !== "ghost") {
      p.poly("#4a3226", [[L + 5, 194], [R - 5, 194], [R - 5, 206], [L + 5, 206]], { soft: 2, line: 3 });
      p.poly("#d9ad4a", [[120, 192], [136, 192], [136, 208], [120, 208]], { soft: 2, line: 3 });
    }

    const [dx, dy, nod, size] = pose.head;
    c.save();
    c.translate(128 + dx, 112 + dy);
    c.rotate(nod);
    c.scale(size, size);
    c.translate(-128, -112);
    head(p, m, { armour, blocky });
    c.restore();
    if (reaching) offArm();

    if (offArt) {
      c.save();
      c.translate(...off);
      c.rotate(-0.35);
      c.scale(-1, 1);
      offArt(p);
      c.restore();
    }
    if (m.shield) {
      const k = m.shield === 1 ? 0.8 : 1;
      c.save();
      c.translate(m.pose ? off[0] + 4 : 84, m.pose ? Math.min(off[1], 188) - 6 : 180);
      c.scale(k, k);
      c.translate(-84, -180);
      p.poly(m.trim, [[54, 146], [84, 137], [114, 146], [112, 194], [84, 228], [56, 194]], { soft: 8, line: 5 });
      p.poly(STEEL, [[78, 152], [90, 152], [90, 210], [84, 217], [78, 210]], { soft: 2, line: 0 });
      p.oval("#d9ad4a", 84, 178, 9, 9, { line: 3 });
      c.restore();
    } else if (!twoHands) p.oval(m.skin, ...off, blocky ? 17 : 11);

    const upright = main && /staff|spear|polearm|bow$/.test(`${main.group} ${main.slug}`);
    const long = twoHands || (main && /two/.test(main.hands || ""));
    const turn = upright ? (m.pose ? Math.min(pose.turn, LONGEST_TIP) * 0.6 : 0.08) : long ? Math.min(pose.turn, 0.5) - (pose.sink ? 0.4 : 0) : pose.turn;
    // Everybody faces right and shows their right side. So of two hands on a weapon, the near
    // one comes across the chest to the lower grip, over the weapon, and the far one is behind
    // it. #2339. On a bow the near one has the string, and on a crossbow the trigger.
    const on = (x, y, by = turn) => [hand[0] + x * Math.cos(by) - y * Math.sin(by), hand[1] + x * Math.sin(by) + y * Math.cos(by)];
    const kind = twoHands ? main.group : "";
    const front = kind === "bow" ? on(14, 0) : kind === "crossbow" ? on(0, -26, turn + 1.1) : hand;
    const frontArm = () => {
      p.limb(sleeve, [[R - 6, 132], [pose.elbow[0] + spread * 2, pose.elbow[1]], front], thin);
      p.oval(m.skin, ...front, blocky ? 17 : 11);
    };
    // The shoulder plate is that arm's, so it goes behind as well.
    const plate = () => metal && !blocky && p.oval(metal, R - 2, 126, 17, 14);
    if (twoHands) {
      frontArm();
      plate();
    }
    if (mainArt) {
      c.save();
      c.translate(...hand);
      c.rotate(turn);
      mainArt(p);
      c.restore();
    }
    if (twoHands) {
      const near = kind === "bow" ? on(-10, 4) : kind === "crossbow" ? hand : on(0, 26);
      p.limb(sleeve, [[L + 10, 134], [(L + near[0]) / 2 - 4, Math.max(near[1], 150) + 14], near], thin);
      p.oval(m.skin, ...near, 11);
    } else frontArm();
    // `plain` may be a bow its card forgot to list, so only the walking dead are given a lump for it.
    if (m.throws && !m.held?.length && THROWN[m.role] && (m.throws !== "plain" || m.pose === "shamble")) THROWN[m.role](p, ELEMENT[m.throws] || ELEMENT.plain, m, hand);
    if (!twoHands) plate();
  });
  c.restore();
}

const LOWER = {
  robe(p, m, { L, R }) {
    p.poly(m.cloth, [[L + 4, 120], [R - 4, 120], [R + 14, FOOT], [L - 14, FOOT]], { soft: 10 });
    p.line([[128, 200], [124, FOOT - 6]], 3);
    p.line([[146, 210], [152, FOOT - 8]], 2);
  },
  legs(p, m, { wide, metal, armour, bones, blocky, legs, sink }) {
    const leg = bones || blocky ? m.skin : armour === "plate" ? metal : "#5a4a42";
    const thick = bones ? 9 : 21 + wide / 2;
    const boot = blocky || bones ? m.skin : "#3d2c24";
    if (legs) {
      const [backKnee, back, frontKnee, front] = legs;
      for (const [hip, knee, foot] of [[116 - wide / 2, backKnee, back], [142 + wide / 2, frontKnee, front]]) {
        p.limb(leg, [[hip, 202 + sink], knee, [foot[0], 274]], thick);
        p.poly(boot, [[foot[0] - 15, 266], [foot[0] + 15, 266], [foot[0] + 27, FOOT], [foot[0] - 16, FOOT]]);
      }
      return;
    }
    p.limb(leg, [[116 - wide / 2, 200], [108 - wide, 276]], thick);
    p.limb(leg, [[142 + wide / 2, 200], [152 + wide, 276]], thick);
    p.poly(boot, [[92 - wide, 268], [122 - wide, 268], [128 - wide, FOOT], [90 - wide, FOOT]]);
    p.poly(boot, [[138 + wide, 268], [168 + wide, 268], [180 + wide, FOOT], [138 + wide, FOOT]]);
  },
  ghost(p, m, { L, R }) {
    p.poly("#c3d2de", [[L, 190], [R, 190], [R + 8, 236], [150, 252], [160, 292], [128, 262], [104, FOOT], [100, 254], [L - 8, 240]], { soft: 12 });
  },
  snake(p, m) {
    p.bend(m.skin, [[196, 284], [240, 284], [232, 244]], 14);
    p.oval(m.skin, 130, 274, 84, 21);
    p.oval(m.skin, 122, 248, 58, 20);
    p.poly(m.skin, [[104, 200], [152, 200], [158, 252], [96, 252]], { soft: 10 });
    for (const y of [214, 228, 242]) p.line([[112, y], [144, y]], 2.5);
  },
  horse(p, m) {
    const coat = m.hair;
    p.bend("#3a2c26", [[36, 226], [6, 236], [16, 284]], 11);
    for (const x of [54, 128]) p.limb(coat, [[x, 236], [x - 4, 262], [x + 2, 286]], 14);
    p.poly(coat, [[28, 212], [60, 194], [150, 198], [160, 236], [130, 252], [40, 250]], { soft: 18 });
    for (const x of [76, 148]) p.limb(coat, [[x, 236], [x + 6, 262], [x + 2, 286]], 15);
    for (const x of [56, 78, 130, 150]) p.poly(INK, [[x - 9, 284], [x + 9, 284], [x + 11, FOOT], [x - 11, FOOT]], { soft: 2, line: 0 });
  },
};

const eyes = (p, x, y, { size = 5, white = false } = {}) => {
  for (const dx of [5, 21]) {
    if (white) p.oval("#fff6df", x + dx, y, size + 2, size + 2, { line: 2.5 });
    p.oval(INK, x + dx, y, size * 0.72, size, { line: 0 });
  }
};
const fang = (p, x, y, s = 1) => p.poly("#fff6df", [[x - 4, y], [x, y - 13 * s], [x + 4, y]], { soft: 1, line: 2.5 });

/** Faces look right. `x, y` is the middle of the skull. */
const FACES = {
  plain(p, m, x, y) {
    p.oval(m.skin, x, y, 31, 34);
    eyes(p, x, y);
    p.line([[x - 1, y - 11], [x + 10, y - 9]], 3.5);
    p.line([[x + 17, y - 9], [x + 26, y - 11]], 3.5);
    p.line([[x + 14, y + 3], [x + 18, y + 10]], 2.5);
    p.line([[x + 7, y + 19], [x + 20, y + 18]], 3);
  },
  elf(p, m, x, y) {
    FACES.plain(p, m, x, y);
    p.poly(m.skin, [[x - 22, y + 4], [x - 54, y - 26], [x - 22, y - 14]], { soft: 2 });
  },
  goblin(p, m, x, y) {
    p.poly(m.skin, [[x - 22, y - 12], [x - 62, y - 24], [x - 24, y + 12]], { soft: 3 });
    p.poly(m.skin, [[x + 24, y - 12], [x + 58, y - 24], [x + 26, y + 12]], { soft: 3 });
    p.oval(m.skin, x, y + 2, 34, 29);
    eyes(p, x, y - 2, { size: 6, white: true });
    p.poly(m.skin, [[x + 9, y + 2], [x + 22, y + 9], [x + 9, y + 12]], { soft: 3, line: 3 });
    p.line([[x - 4, y + 18], [x + 24, y + 17]], 3);
    fang(p, x + 4, y + 27, 0.6);
  },
  orc(p, m, x, y) {
    FACES.elf(p, m, x, y);
    p.poly(m.skin, [[x - 12, y + 12], [x + 30, y + 10], [x + 26, y + 34], [x - 6, y + 36]], { soft: 8, line: 3 });
    fang(p, x + 4, y + 22);
    fang(p, x + 22, y + 21);
  },
  ogre(p, m, x, y) {
    p.oval(m.skin, x, y + 3, 30, 33);
    p.poly(m.skin, [[x - 18, y - 14], [x + 32, y - 14], [x + 32, y - 3], [x - 12, y - 3]], { soft: 4, line: 3 });
    eyes(p, x, y + 3, { size: 3.5 });
    p.oval(m.skin, x + 15, y + 13, 9, 7, { line: 3 });
    p.line([[x - 2, y + 25], [x + 24, y + 24]], 4);
    fang(p, x + 19, y + 26, 0.7);
  },
  muzzle(p, m, x, y, { long = 1, ears = "point" } = {}) {
    if (ears === "point") for (const d of [-20, 8]) p.poly(m.skin, [[x + d, y - 22], [x + d - 2, y - 58], [x + d + 20, y - 26]], { soft: 3 });
    if (ears === "round") for (const d of [-20, 18]) p.oval(m.skin, x + d, y - 28, 14, 14);
    p.oval(m.skin, x - 2, y, 31, 32);
    p.poly(m.skin, [[x + 4, y - 8], [x + 22 + 26 * long, y + 2], [x + 22 + 26 * long, y + 16], [x + 6, y + 22]], { soft: 8 });
    p.oval(INK, x + 20 + 26 * long, y + 4, 6, 5, { line: 0 });
    p.line([[x + 14, y + 14], [x + 20 + 24 * long, y + 13]], 3);
    fang(p, x + 14 + 20 * long, y + 14, -0.8);
    p.oval("#ffd75e", x + 7, y - 8, 5, 5, { line: 3 });
  },
  dog: (p, m, x, y) => FACES.muzzle(p, m, x, y),
  cat: (p, m, x, y) => FACES.muzzle(p, m, x, y, { long: 0.25 }),
  rat(p, m, x, y) {
    FACES.muzzle(p, m, x, y, { long: 0.9, ears: "round" });
    for (const d of [-5, 3]) p.line([[x + 36, y + 9], [x + 50, y + 9 + d * 2.4]], 2);
  },
  bull(p, m, x, y) {
    p.bend("#e8dcc0", [[x - 14, y - 20], [x - 58, y - 24], [x - 44, y - 58]], 10);
    p.bend("#e8dcc0", [[x + 16, y - 20], [x + 60, y - 24], [x + 46, y - 58]], 10);
    p.oval(m.skin, x, y - 2, 31, 32);
    p.oval("#c9a58a", x + 14, y + 17, 22, 16);
    for (const d of [7, 21]) p.oval(INK, x + d, y + 15, 3, 4, { line: 0 });
    p.oval(null, x + 14, y + 27, 7, 7, { line: 3 });
    eyes(p, x, y - 7);
  },
  horned(p, m, x, y) {
    p.bend("#e8dcc0", [[x - 16, y - 22], [x - 48, y - 34], [x - 34, y - 64]], 8);
    p.bend("#e8dcc0", [[x + 18, y - 22], [x + 48, y - 34], [x + 34, y - 64]], 8);
    FACES.plain(p, m, x, y);
    p.poly(m.skin, [[x + 2, y + 28], [x + 24, y + 26], [x + 16, y + 50]], { soft: 2, line: 3 });
  },
  lizard(p, m, x, y) {
    for (const [a, b] of [[-26, -20], [-32, 0], [-26, 20]]) p.poly(m.trim, [[x + a + 8, y + b - 10], [x + a - 14, y + b - 4], [x + a + 8, y + b + 9]], { soft: 1, line: 3 });
    FACES.muzzle(p, m, x, y, { long: 1.1, ears: "" });
    p.line([[x - 4, y - 16], [x + 16, y - 13]], 5);
  },
  snake(p, m, x, y) {
    p.poly(m.skin, [[x - 40, y + 22], [x - 34, y - 26], [x, y - 40], [x + 32, y - 26], [x + 36, y + 22], [x, y + 40]], { soft: 14 });
    FACES.muzzle(p, m, x + 2, y, { long: 0.5, ears: "" });
    p.line([[x + 38, y + 12], [x + 54, y + 16], [x + 62, y + 10]], 3, "#c2352b");
  },
  fish(p, m, x, y) {
    p.poly(m.trim, [[x - 22, y - 10], [x - 34, y - 52], [x + 4, y - 40], [x + 18, y - 26]], { soft: 4 });
    p.oval(m.skin, x + 2, y, 34, 31);
    p.oval("#fff6df", x + 10, y - 8, 10, 10, { line: 3 });
    p.oval(INK, x + 12, y - 8, 4, 5, { line: 0 });
    p.line([[x + 6, y + 16], [x + 35, y + 9]], 4);
    for (const d of [-22, -15]) p.line([[x + d, y + 2], [x + d + 3, y + 18]], 3);
  },
  frog(p, m, x, y) {
    p.oval(m.skin, x + 2, y + 6, 40, 27);
    for (const d of [-14, 22]) {
      p.oval(m.skin, x + d, y - 18, 14, 14);
      p.oval("#ffd75e", x + d + 2, y - 19, 7, 7, { line: 2.5 });
      p.oval(INK, x + d + 2, y - 19, 5, 2, { line: 0 });
    }
    p.line([[x - 24, y + 12], [x + 8, y + 20], [x + 40, y + 9]], 4);
  },
  bird(p, m, x, y) {
    p.poly(m.trim, [[x - 18, y - 22], [x - 42, y - 48], [x - 6, y - 36]], { soft: 3 });
    p.oval(m.skin, x - 2, y, 31, 33);
    p.poly("#e0a63a", [[x + 16, y - 9], [x + 62, y + 6], [x + 48, y + 16], [x + 18, y + 15]], { soft: 4 });
    p.line([[x + 20, y + 5], [x + 52, y + 9]], 3);
    p.oval("#fff6df", x + 6, y - 8, 7, 7, { line: 3 });
    p.oval(INK, x + 7, y - 8, 3.4, 4, { line: 0 });
  },
  insect(p, m, x, y) {
    for (const d of [-8, 14]) p.bend(m.skin, [[x + d, y - 26], [x + d * 2, y - 60], [x + d * 2 + 22, y - 62]], 3);
    p.poly(m.skin, [[x - 30, y - 26], [x + 32, y - 28], [x + 30, y + 12], [x + 12, y + 38], [x - 12, y + 22]], { soft: 12 });
    p.oval("#c2352b", x + 2, y - 6, 11, 14, { line: 3, turn: 0.3 });
    p.oval("#c2352b", x + 26, y - 8, 7, 12, { line: 3 });
    p.bend(m.trim, [[x + 6, y + 28], [x + 6, y + 48], [x + 22, y + 44]], 4);
    p.bend(m.trim, [[x + 22, y + 24], [x + 40, y + 40], [x + 26, y + 46]], 4);
  },
  squid(p, m, x, y) {
    p.oval(m.skin, x - 2, y - 8, 34, 36);
    for (const [d, e] of [[-8, -14], [4, 2], [16, 18], [27, 32]]) p.bend(m.skin, [[x + d, y + 12], [x + e - 6, y + 40], [x + e + 6, y + 56]], 8);
    for (const d of [3, 22]) p.oval("#fff6df", x + d, y - 6, 7, 6, { line: 3 });
  },
  skull(p, m, x, y) {
    p.oval(m.skin, x, y - 2, 31, 31);
    p.poly(m.skin, [[x - 8, y + 16], [x + 28, y + 16], [x + 24, y + 36], [x - 2, y + 36]], { soft: 5 });
    p.oval(INK, x + 1, y - 2, 8, 10, { line: 0 });
    p.oval(INK, x + 21, y - 2, 7, 9, { line: 0 });
    for (const d of [4, 12, 20]) p.line([[x + d, y + 22], [x + d, y + 33]], 2.5);
  },
  corpse(p, m, x, y) {
    FACES.plain(p, m, x, y);
    p.oval("#fff6df", x + 5, y, 7, 7, { line: 2.5 });
    p.oval("#7b2b22", x - 14, y - 16, 10, 7, { line: 2.5 });
    p.poly(INK, [[x + 2, y + 15], [x + 25, y + 14], [x + 20, y + 27], [x + 6, y + 27]], { soft: 3, line: 0 });
    fang(p, x + 9, y + 15, -0.6);
    fang(p, x + 18, y + 15, -0.6);
  },
  pale(p, m, x, y) {
    FACES.elf(p, m, x, y);
    for (const d of [5, 21]) p.oval("#c2352b", x + d, y, 4, 5, { line: 2 });
    fang(p, x + 9, y + 19, -0.7);
    fang(p, x + 19, y + 19, -0.7);
  },
  mask(p, m, x, y) {
    p.poly(m.trim, [[x - 38, y + 42], [x - 38, y - 22], [x - 2, y - 52], [x + 34, y - 30], [x + 38, y + 36], [x, y + 48]], { soft: 16 });
    p.oval("#17121a", x + 8, y + 2, 24, 29, { line: 3 });
    for (const d of [2, 18]) p.oval("#ffd75e", x + d, y - 1, 4, 4, { line: 0 });
  },
  ram(p, m, x, y) {
    FACES.muzzle(p, m, x, y, { long: 0.5, ears: "" });
    for (const d of [-20, 12]) {
      for (const [ink, w] of [[INK, 19], ["#d8c49a", 12]]) {
        p.c.beginPath();
        p.c.arc(x + d, y - 10, 21, -1.2, 3.6, true);
        p.c.strokeStyle = ink;
        p.c.lineWidth = w;
        p.c.stroke();
      }
      for (const t of [-2, -2.8, -3.6, -4.4, -5.2]) p.line([[x + d + 16 * Math.cos(t), y - 10 + 16 * Math.sin(t)], [x + d + 26 * Math.cos(t), y - 10 + 26 * Math.sin(t)]], 2);
    }
  },
  elephant(p, m, x, y) {
    p.oval(m.skin, x - 30, y + 2, 24, 32);
    p.oval(m.skin, x + 2, y - 4, 32, 34);
    p.bend(m.skin, [[x + 22, y + 6], [x + 46, y + 40], [x + 20, y + 62]], 14);
    for (const d of [2, 14]) p.bend("#fff6df", [[x + d, y + 20], [x + d + 22, y + 40], [x + d + 38, y + 18]], 6);
    eyes(p, x, y - 6, { size: 4 });
  },
  frost(p, m, x, y) {
    for (const [d, h] of [[-26, 30], [-13, 44], [2, 56], [17, 44], [30, 30]]) p.poly("#eaf7fd", [[x + d - 9, y - 18], [x + d, y - 18 - h], [x + d + 9, y - 18]], { soft: 1, line: 3 });
    FACES.plain(p, m, x, y);
  },
  flame(p, m, x, y) {
    p.poly("#d8432b", [[x - 38, y + 20], [x - 46, y - 24], [x - 28, y - 14], [x - 26, y - 62], [x - 4, y - 38], [x + 12, y - 76], [x + 22, y - 38], [x + 42, y - 50], [x + 38, y + 20], [x, y + 40]], { soft: 6 });
    p.poly("#ffcf5a", [[x - 24, y + 18], [x - 26, y - 18], [x - 8, y - 14], [x + 8, y - 44], [x + 18, y - 14], [x + 28, y - 18], [x + 26, y + 18], [x, y + 32]], { soft: 6, line: 0 });
    eyes(p, x - 6, y + 2, { size: 6 });
    p.line([[x - 4, y + 18], [x + 18, y + 17]], 4);
  },
  storm(p, m, x, y) {
    for (const [a, b, r] of [[-24, -20, 20], [0, -32, 24], [26, -20, 19]]) p.oval("#5d6a90", x + a, y + b, r, r * 0.8);
    FACES.plain(p, m, x, y);
    for (const d of [-34, 40]) p.poly("#ffe36b", [[x + d, y - 12], [x + d - 12, y + 14], [x + d - 2, y + 12], [x + d - 10, y + 38], [x + d + 12, y + 6], [x + d + 2, y + 8]], { soft: 1, line: 3 });
  },
  stone(p, m, x, y) {
    p.poly(m.skin, [[x - 30, y - 30], [x + 30, y - 30], [x + 30, y + 30], [x - 30, y + 30]], { soft: 6 });
    p.poly("#ffcf5a", [[x - 8, y - 8], [x + 24, y - 8], [x + 24, y + 2], [x - 8, y + 2]], { soft: 2, line: 3 });
  },
  plant(p, m, x, y) {
    for (const [a, b, t] of [[-26, -28, 0.7], [0, -42, 0], [26, -28, -0.7]]) p.oval("#7fa84a", x + a, y + b, 11, 20, { turn: -t });
    FACES.plain(p, m, x, y);
  },
};
const SMOOTH = new Set(["plain", "human", "elf", "dwarf", "small", "orc", "pale", "corpse", "horned"]);

const hasHair = (kind) => SMOOTH.has(kind) || !FACES[kind];

function head(p, m, { armour, blocky }) {
  const x = 130;
  const y = 82;
  const kind = blocky && !m.head ? "stone" : m.head;
  const hairy = hasHair(kind);
  const caster = (m.held || []).some((w) => w.group === "implement");
  const hat = armour === "cloth" && caster && hairy && m.style !== 1;
  const hood = armour === "leather" && hairy && m.style !== 2;
  const helm = hairy && kind !== "horned" && (armour === "plate" || m.helm);
  if (hairy && !hood && m.style === 2) p.oval(m.hair, x - 8, y + 6, 36, 40);
  (FACES[kind] || FACES.plain)(p, m, x, y);
  if (m.beard && hairy) {
    p.poly(m.hair, [[x - 14, y + 12], [x + 6, y + 16], [x + 28, y + 12], [x + 20, y + 46], [x + 8, y + 58], [x - 8, y + 42]], { soft: 7 });
  }
  if (hat) {
    p.poly(m.cloth, [[x - 26, y - 20], [x - 4, y - 58], [x - 30, y - 78], [x + 14, y - 66], [x + 28, y - 20]], { soft: 6 });
    p.oval(m.cloth, x, y - 18, 46, 10);
  } else if (hood) {
    p.poly(m.trim, [[x - 8, y + 40], [x - 40, y + 30], [x - 40, y - 20], [x - 6, y - 48], [x + 30, y - 32], [x + 32, y - 14], [x + 4, y - 20], [x - 12, y + 4]], { soft: 12 });
  } else if (helm) {
    p.poly(STEEL, [[x - 34, y + 8], [x - 33, y - 30], [x, y - 44], [x + 32, y - 28], [x + 33, y - 12], [x - 8, y - 12], [x - 12, y + 22]], { soft: 12 });
    p.line([[x - 32, y - 14], [x + 32, y - 14]], 3);
  } else if (hairy && !(kind === "orc" && m.style === 0) && kind !== "corpse") {
    p.poly(m.hair, [[x - 34, y + 10], [x - 34, y - 26], [x - 4, y - 44], [x + 32, y - 28], [x + 32, y - 12], [x + 12, y - 20], [x - 14, y - 10], [x - 20, y + 14]], { soft: 9 });
  }
}

// --------------------------------------------------------------- creatures

/** A four-legged animal facing right. The options are what tells one from another. */
function fourLegs(p, m, o) {
  const { high = 190, long = 74, deep = 42, leg = 17, neck = [196, 128], skull = 26, muzzle = 30, ears = "point", tail = "up", hoof = false, belly = false } = o;
  const coat = m.skin;
  const hip = 122 - long * 0.68;
  const chest = 122 + long * 0.68;
  if (tail === "up") p.bend(coat, [[hip - 14, high], [12, high - 14], [22, high - 62]], 12);
  if (tail === "long") p.bend(coat, [[hip - 10, high], [-6, high + 34], [18, high + 74]], 7);
  if (tail === "tuft") {
    p.bend(coat, [[hip - 10, high - 10], [16, high + 6], [24, high + 58]], 5);
    p.oval(INK, 24, high + 64, 8, 13, { line: 0 });
  }
  if (tail === "hair") p.bend(m.hair, [[hip - 12, high - 12], [8, high + 6], [16, high + 76]], 14);
  const legs = (x, w) => {
    p.limb(coat, [[x, high + 16], [x - 4, (high + 300) / 2], [x + 2, 288]], w);
    if (hoof) p.poly(INK, [[x - 9, 280], [x + 12, 280], [x + 15, FOOT], [x - 11, FOOT]], { soft: 2, line: 0 });
  };
  legs(hip + 6, leg - 2);
  legs(chest - 14, leg - 2);
  p.limb(coat, [[chest - 8, high - 4], [(chest + neck[0]) / 2 + 6, (high + neck[1]) / 2], neck], skull * 1.35);
  p.oval(coat, 122, high, long, deep);
  if (belly) p.oval("#ffffff33", 122, high + deep * 0.5, long * 0.7, deep * 0.35, { line: 0 });
  legs(hip - 8, leg);
  legs(chest + 6, leg);
  const [x, y] = neck;
  if (o.mane) p.poly(m.hair, [[x + 8, y - 30], [x - 24, y - 24], [x - 44, y + 24], [x - 40, y + 60], [x - 20, y + 40], [x - 10, y]], { soft: 8 });
  if (o.ruff) p.oval(m.hair, x - 4, y + 4, skull + 17, skull + 17);
  if (ears === "point") for (const d of [-14, 6]) p.poly(coat, [[x + d - 6, y - skull * 0.6], [x + d - 2, y - skull - 24], [x + d + 13, y - skull * 0.7]], { soft: 3 });
  if (ears === "round") for (const d of [-14, 10]) p.oval(coat, x + d, y - skull * 0.85, 10, 10);
  p.oval(coat, x, y, skull, skull * 0.95);
  if (muzzle) {
    p.poly(coat, [[x + 4, y - 8], [x + skull * 0.6 + muzzle, y + 2], [x + skull * 0.6 + muzzle - 2, y + 19], [x + 2, y + skull * 0.8]], { soft: 8 });
    p.oval(INK, x + skull * 0.6 + muzzle - 4, y + 5, 6, 5, { line: 0 });
    p.line([[x + 12, y + 16], [x + skull * 0.6 + muzzle - 5, y + 14]], 3);
    if (!hoof) fang(p, x + skull * 0.6 + muzzle - 12, y + 14, -0.8);
  }
  p.oval("#ffd75e", x + 8, y - 6, 5, 5, { line: 3 });
  if (o.tusks) for (const d of [16, 26]) p.bend("#fff6df", [[x + d, y + 18], [x + d + 14, y + 22], [x + d + 14, y + 2]], 4);
  if (o.antlers) {
    for (const d of [-6, 8]) {
      p.bend("#e8dcc0", [[x + d, y - 16], [x + d - 22, y - 44], [x + d - 4, y - 74]], 5);
      for (const [a, b] of [[-11, -38], [-10, -56]]) p.limb("#e8dcc0", [[x + d + a, y + b], [x + d + a + 18, y + b - 12]], 4);
    }
  }
  if (o.horns) for (const d of [-8, 8]) p.bend("#e8dcc0", [[x + d, y - 20], [x + d + 26, y - 30], [x + d + 28, y - 54]], 7);
  if (o.stripes) for (const d of [-40, -18, 4, 26]) p.line([[122 + d, high - deep * 0.9], [116 + d, high - deep * 0.2]], 5);
  if (o.ridge) for (let d = -52; d < 50; d += 17) p.poly(m.hair, [[114 + d, high - deep + 8], [118 + d, high - deep - 16], [132 + d, high - deep + 8]], { soft: 1, line: 3 });
}

const wing = (p, fill, dx, dy = 0) => {
  p.poly(fill, [[118, 186], [96, 96], [58, 34], [28, 74], [2, 138], [30, 130], [46, 164], [70, 150], [84, 188]].map(([x, y]) => [x + dx, y + dy]), { soft: 4 });
};
const feathers = (p, fill, dx, dy = 0) => {
  p.poly(fill, [[128, 178], [104, 84], [44, 30], [14, 40], [34, 66], [12, 78], [38, 98], [22, 114], [52, 128], [44, 148], [84, 172]].map(([x, y]) => [x + dx, y + dy]), { soft: 6 });
};
const legsOut = (p, colour, list, w) => {
  for (const [a, b, d] of list) {
    p.limb(colour, [a, b], w);
    p.limb(colour, [b, d], w - 1);
  }
};

const CREATURES = {
  ape(p, m) {
    p.limb(m.skin, [[104, 220], [92, 288]], 27);
    p.limb(m.skin, [[150, 220], [160, 288]], 27);
    p.poly(m.skin, [[70, 124], [186, 124], [174, 238], [84, 238]], { soft: 34 });
    p.oval("#ffffff22", 130, 184, 30, 38, { line: 0 });
    p.limb(m.skin, [[78, 142], [28, 206], [44, 278]], 27);
    p.limb(m.skin, [[178, 142], [232, 204], [214, 278]], 27);
    p.oval(m.skin, 134, 92, 38, 38);
    p.oval("#c9a58a", 144, 102, 25, 24);
    p.line([[128, 84], [166, 84]], 6);
    for (const x of [138, 156]) p.oval(INK, x, 94, 4, 4, { line: 0 });
    p.line([[132, 114], [160, 113]], 4);
    fang(p, 138, 114, -0.8);
    fang(p, 154, 114, -0.8);
  },
  wolf: (p, m) => fourLegs(p, m, { muzzle: 32 }),
  cat: (p, m) => fourLegs(p, m, { high: 204, deep: 33, long: 80, neck: [204, 160], skull: 25, muzzle: 11, ears: "round", tail: "up", stripes: m.style > 0, ruff: m.style === 0 }),
  bear: (p, m) => fourLegs(p, m, { high: 182, deep: 60, long: 84, leg: 29, neck: [202, 136], skull: 34, muzzle: 22, ears: "round", tail: "" }),
  boar: (p, m) => fourLegs(p, m, { high: 208, deep: 48, long: 78, leg: 16, neck: [198, 194], skull: 31, muzzle: 28, tusks: true, ridge: true, tail: "tuft", hoof: true }),
  horse: (p, m) => fourLegs(p, m, { high: 184, deep: 37, long: 74, leg: 14, neck: [198, 88], skull: 21, muzzle: 38, mane: true, tail: "hair", hoof: true }),
  deer: (p, m) => fourLegs(p, m, { high: 184, deep: 36, long: 72, leg: 11, neck: [198, 96], skull: 20, muzzle: 28, antlers: true, tail: "", hoof: true }),
  bull: (p, m) => fourLegs(p, m, { high: 184, deep: 57, long: 84, leg: 23, neck: [204, 160], skull: 32, muzzle: 24, ears: "", horns: true, tail: "tuft", hoof: true }),
  rat: (p, m) => fourLegs(p, m, { high: 234, deep: 37, long: 72, leg: 11, neck: [196, 222], skull: 23, muzzle: 34, ears: "round", tail: "long" }),
  lizard(p, m) {
    p.bend(m.skin, [[74, 246], [22, 262], [-8, 226]], 23);
    for (const x of [80, 164]) p.limb(m.skin, [[x, 254], [x + 16, 288]], 15);
    p.poly(m.skin, [[52, 250], [80, 216], [160, 214], [196, 236], [184, 266], [84, 272]], { soft: 20 });
    for (let x = 66; x < 176; x += 17) p.poly(m.trim, [[x, 224], [x + 8, 200], [x + 17, 222]], { soft: 1, line: 3 });
    p.poly(m.skin, [[168, 218], [200, 206], [252, 230], [252, 242], [204, 244], [248, 252], [214, 262], [176, 260]], { soft: 6 });
    for (const x of [216, 230, 243]) fang(p, x, 240, -0.7);
    p.oval("#ffd75e", 200, 218, 6, 5, { line: 3 });
    for (const x of [62, 188]) p.limb(m.skin, [[x, 256], [x - 10, 288]], 17);
  },
  raptor(p, m) {
    p.bend(m.skin, [[100, 180], [30, 196], [-6, 138]], 21);
    p.limb(m.skin, [[126, 206], [160, 240], [138, 286]], 17);
    p.oval(m.skin, 122, 184, 52, 38, { turn: -0.35 });
    p.limb(m.skin, [[150, 166], [196, 146], [180, 92]], 29);
    p.limb(m.skin, [[156, 186], [186, 204], [198, 186]], 9);
    p.limb(m.skin, [[106, 206], [138, 244], [104, 286]], 21);
    p.poly(INK, [[92, 284], [134, 284], [142, FOOT], [90, FOOT]], { soft: 3, line: 0 });
    p.poly(m.skin, [[156, 92], [172, 62], [204, 58], [248, 84], [246, 96], [208, 98], [238, 110], [202, 120], [168, 114]], { soft: 6 });
    for (const x of [214, 228, 240]) fang(p, x, 96, -0.7);
    p.oval("#ffd75e", 196, 76, 6, 5, { line: 3 });
    for (const d of [0, 16, 32]) p.line([[96 + d, 152 + d / 4], [90 + d, 178]], 4);
  },
  dragon: winged,
  drake(p, m) {
    p.bend(m.skin, [[80, 222], [12, 256], [6, 188]], 17);
    p.poly(m.trim, [[6, 196], [-10, 172], [14, 158], [24, 180]], { soft: 3 });
    for (const x of [92, 168]) p.limb(m.skin, [[x, 220], [x + 12, 286]], 19);
    p.oval(m.skin, 122, 204, 64, 43);
    for (const x of [70, 158]) p.limb(m.skin, [[x, 224], [x - 6, 286]], 23);
    p.limb(m.skin, [[156, 190], [206, 172], [190, 122]], 31);
    for (const [x, y] of [[80, 174], [102, 164], [126, 160], [148, 160], [168, 142], [168, 120]]) p.poly(m.trim, [[x - 9, y + 8], [x - 10, y - 17], [x + 9, y + 5]], { soft: 1, line: 3 });
    p.poly(m.skin, [[166, 122], [174, 90], [206, 84], [250, 106], [250, 122], [214, 128], [240, 138], [204, 146], [176, 142]], { soft: 5 });
    for (const x of [222, 236]) fang(p, x, 124, -0.8);
    p.oval("#ffd75e", 204, 104, 6, 5, { line: 3 });
  },
  snake(p, m) {
    p.bend(m.skin, [[206, 284], [250, 282], [244, 246]], 13);
    p.oval(m.skin, 122, 272, 92, 23);
    p.oval(m.skin, 116, 244, 68, 22);
    p.oval(m.skin, 118, 218, 46, 19);
    p.limb(m.skin, [[112, 212], [60, 140], [142, 104]], 31);
    for (const [x, y] of [[62, 268], [104, 274], [148, 274], [78, 242], [122, 246]]) p.poly(m.trim, [[x, y - 9], [x + 14, y], [x, y + 9], [x - 14, y]], { soft: 2, line: 2.5 });
    p.poly(m.skin, [[122, 100], [142, 70], [184, 70], [222, 96], [214, 114], [170, 126], [132, 124]], { soft: 11 });
    p.oval("#ffd75e", 176, 88, 6, 6, { line: 3 });
    fang(p, 200, 114, -1.3);
    p.line([[218, 106], [238, 112], [248, 104]], 3, "#c2352b");
  },
  bird(p, m) {
    feathers(p, m.trim, 36, 4);
    p.poly(m.skin, [[92, 196], [30, 226], [22, 254], [60, 252], [108, 224]], { soft: 5 });
    for (const x of [118, 146]) p.limb("#e0a63a", [[x, 230], [x + 4, 286]], 6);
    for (const x of [122, 150]) p.line([[x - 13, FOOT - 3], [x + 16, FOOT - 3]], 7, "#e0a63a");
    p.oval(m.skin, 130, 192, 50, 44, { turn: -0.4 });
    p.oval(m.skin, 176, 134, 29, 29);
    p.poly("#e0a63a", [[194, 124], [238, 142], [222, 156], [194, 148]], { soft: 5 });
    p.oval("#fff6df", 182, 126, 7, 7, { line: 3 });
    p.oval(INK, 184, 126, 3, 4, { line: 0 });
    feathers(p, m.skin, -8, 14);
  },
  "winged-beast"(p, m) {
    feathers(p, m.trim, 40, -6);
    fourLegs(p, m, { high: 206, deep: 38, neck: [200, 136], skull: 25, muzzle: 0, ears: "point", tail: "tuft" });
    p.poly("#e0a63a", [[212, 128], [252, 146], [238, 162], [210, 154]], { soft: 5 });
    feathers(p, m.trim, 0, 6);
  },
  bat(p, m) {
    for (const s of [-1, 1]) {
      p.poly(m.skin, [[0, 156], [40, 96], [124, 70], [112, 130], [120, 178], [86, 166], [70, 204], [44, 178], [10, 206]].map(([x, y]) => [128 + s * x, y]), { soft: 4 });
      for (const [x, y] of [[112, 130], [86, 166], [44, 178]]) p.line([[128 + s * 40, 98], [128 + s * x, y]], 3);
      p.poly(m.skin, [[128 + s * 6, 122], [128 + s * 26, 78], [128 + s * 30, 128]], { soft: 3 });
    }
    p.oval(m.skin, 128, 178, 29, 42);
    p.oval(m.skin, 128, 138, 29, 27);
    for (const s of [-1, 1]) {
      p.oval("#ffd75e", 128 + s * 11, 134, 6, 6, { line: 3 });
      fang(p, 128 + s * 6, 152, -0.9);
    }
    stalk(p, 218);
  },
  fish(p, m) {
    p.poly(m.trim, [[96, 144], [126, 88], [162, 142]], { soft: 5 });
    p.poly(m.skin, [[56, 172], [8, 122], [18, 176], [8, 232]], { soft: 6 });
    p.poly(m.skin, [[40, 176], [96, 132], [176, 130], [246, 168], [238, 190], [176, 222], [94, 218]], { soft: 24 });
    p.poly(m.trim, [[126, 190], [104, 236], [152, 214]], { soft: 4 });
    p.line([[242, 182], [204, 188]], 4);
    for (const x of [212, 224, 235]) fang(p, x, 184, -0.6);
    p.oval("#fff6df", 204, 158, 9, 9, { line: 3 });
    p.oval(INK, 206, 158, 4, 5, { line: 0 });
    for (const x of [160, 170]) p.line([[x, 154], [x - 5, 192]], 3);
    stalk(p, 220);
  },
  squid(p, m) {
    for (const [a, b, d] of [[70, -6, 22], [92, 44, 66], [116, 98, 108], [140, 158, 150], [164, 212, 192], [186, 262, 236]]) p.bend(m.skin, [[a, 188], [b, 256], [d, 284]], 15);
    p.poly(m.skin, [[62, 196], [58, 116], [98, 58], [158, 58], [198, 116], [194, 196], [128, 218]], { soft: 34 });
    for (const x of [104, 156]) {
      p.oval("#ffd75e", x, 150, 15, 13);
      p.oval(INK, x, 150, 4, 10, { line: 0 });
    }
    for (const [x, y] of [[96, 98], [128, 84], [160, 104]]) p.oval(m.trim, x, y, 8, 6, { line: 2.5 });
  },
  worm(p, m) {
    p.bend(m.skin, [[40, 280], [150, 292], [118, 180]], 50);
    p.bend(m.skin, [[118, 190], [92, 100], [172, 92]], 56);
    for (const [a, b] of [[[66, 256], [62, 304]], [[106, 244], [122, 292]], [[96, 204], [146, 206]], [[88, 160], [140, 176]], [[106, 114], [142, 144]]]) p.line([a, b], 3);
    p.oval("#5b1f24", 186, 92, 27, 34, { turn: 0.1 });
    for (let i = 0; i < 9; i++) {
      const t = (i / 9) * Math.PI * 2;
      const [x, y] = [186 + Math.cos(t) * 24, 92 + Math.sin(t) * 31];
      p.poly("#fff6df", [[x - 5, y], [186 + Math.cos(t) * 11, 92 + Math.sin(t) * 15], [x + 5, y]], { soft: 1, line: 2 });
    }
  },
  spider,
  scorpion(p, m) {
    p.bend(m.skin, [[70, 238], [-14, 160], [66, 88]], 21);
    p.bend(m.skin, [[66, 88], [112, 62], [134, 104]], 15);
    p.poly(m.trim, [[120, 96], [150, 98], [144, 138]], { soft: 3 });
    legsOut(p, m.skin, [[[92, 252], [66, 226], [50, 290]], [[114, 256], [96, 230], [84, 290]], [[136, 256], [150, 230], [140, 290]], [[154, 252], [180, 230], [172, 290]]], 8);
    p.poly(m.skin, [[56, 242], [84, 216], [160, 216], [184, 242], [150, 266], [84, 266]], { soft: 16 });
    p.limb(m.skin, [[164, 232], [206, 236], [204, 192]], 11);
    p.poly(m.skin, [[190, 196], [192, 150], [214, 138], [208, 168], [232, 148], [234, 180], [214, 202]], { soft: 6 });
    for (const x of [160, 172]) p.oval("#ff5a46", x, 232, 4, 4, { line: 2 });
  },
  insect(p, m) {
    legsOut(p, m.skin, [[[90, 232], [66, 210], [44, 290]], [[122, 238], [112, 212], [96, 290]], [[150, 236], [174, 212], [166, 290]], [[176, 228], [210, 218], [210, 290]]], 8);
    p.poly(m.skin, [[30, 214], [60, 162], [120, 150], [158, 176], [160, 226], [104, 246], [50, 240]], { soft: 26 });
    p.line([[40, 206], [100, 184], [158, 194]], 4);
    p.oval(m.trim, 88, 214, 13, 9, { line: 3 });
    p.oval(m.skin, 170, 202, 30, 28);
    p.oval(m.skin, 208, 192, 23, 22);
    p.oval("#c2352b", 212, 184, 9, 11, { line: 3 });
    p.bend(m.trim, [[222, 202], [254, 206], [240, 226]], 6);
    p.bend(m.skin, [[204, 172], [206, 132], [240, 126]], 3);
    p.bend(m.skin, [[214, 172], [226, 144], [250, 148]], 3);
  },
  crab(p, m) {
    legsOut(p, m.skin, [[[74, 240], [34, 220], [22, 288]], [[96, 252], [70, 246], [62, 290]], [[160, 252], [186, 246], [194, 290]], [[182, 240], [222, 220], [234, 288]]], 10);
    for (const s of [-1, 1]) {
      const X = (v) => 128 + s * v;
      p.limb(m.skin, [[X(56), 216], [X(98), 200], [X(90), 166]], 13);
      p.poly(m.skin, [[X(72), 172], [X(66), 118], [X(92), 98], [X(90), 134], [X(118), 106], [X(120), 148], [X(100), 178]], { soft: 7 });
      p.line([[X(18), 200], [X(20), 176]], 7);
      p.oval("#fff6df", X(20), 170, 9, 9, { line: 3 });
      p.oval(INK, X(20), 170, 4, 4, { line: 0 });
    }
    p.poly(m.skin, [[54, 220], [86, 192], [170, 192], [202, 220], [174, 264], [82, 264]], { soft: 22 });
    p.line([[106, 240], [150, 240]], 4);
  },
  frog(p, m) {
    p.oval(m.skin, 82, 254, 48, 34, { turn: -0.4 });
    p.poly(m.skin, [[60, 278], [128, 280], [136, FOOT], [50, FOOT]], { soft: 6 });
    p.poly(m.skin, [[58, 250], [100, 176], [178, 146], [232, 174], [232, 204], [180, 252], [120, 270]], { soft: 28 });
    p.limb(m.skin, [[172, 234], [196, 262], [190, 288]], 15);
    p.oval(m.skin, 178, 144, 19, 19);
    p.oval("#ffd75e", 182, 142, 11, 11, { line: 3 });
    p.oval(INK, 183, 142, 8, 3, { line: 0 });
    p.line([[164, 200], [204, 206], [236, 188]], 5);
    for (const [x, y] of [[106, 206], [130, 190], [98, 234]]) p.oval(m.trim, x, y, 8, 6, { line: 2.5 });
  },
  turtle(p, m) {
    p.bend(m.skin, [[54, 262], [30, 272], [18, 262]], 9);
    for (const x of [82, 176]) p.limb(m.skin, [[x, 254], [x, 286]], 25);
    p.limb(m.skin, [[178, 240], [214, 236], [222, 204]], 25);
    p.oval(m.skin, 226, 196, 23, 20);
    p.oval("#ffd75e", 232, 190, 5, 5, { line: 3 });
    p.line([[232, 204], [248, 202]], 3);
    p.poly("#7a5a35", [[34, 256], [52, 188], [112, 152], [172, 176], [206, 256]], { soft: 28 });
    p.poly("#96703f", [[90, 186], [128, 176], [150, 206], [130, 236], [88, 232]], { soft: 6, line: 3 });
    for (const [a, b] of [[[90, 186], [66, 178]], [[128, 176], [140, 162]], [[150, 206], [186, 204]], [[130, 236], [138, 256]], [[88, 232], [70, 252]]]) p.line([a, b], 3);
  },
  hydra(p, m) {
    p.bend(m.skin, [[74, 236], [10, 262], [4, 204]], 17);
    const neck = (a, b, d, w = 21) => {
      p.bend(m.skin, [a, b, d], w);
      const [x, y] = d;
      p.poly(m.skin, [[x - 18, y + 4], [x - 6, y - 20], [x + 16, y - 20], [x + 42, y - 2], [x + 38, y + 10], [x + 4, y + 16]], { soft: 7 });
      p.oval("#ffd75e", x + 13, y - 7, 5, 5, { line: 2.5 });
      fang(p, x + 32, y + 9, -0.7);
    };
    neck([110, 200], [40, 130], [62, 70]);
    neck([124, 196], [98, 92], [126, 42]);
    neck([150, 196], [220, 116], [186, 74]);
    for (const x of [90, 162]) p.limb(m.skin, [[x, 236], [x, 286]], 25);
    p.oval(m.skin, 122, 222, 68, 45);
    neck([152, 208], [230, 204], [204, 144], 23);
    neck([110, 206], [24, 190], [44, 140], 21);
    for (const x of [72, 180]) p.limb(m.skin, [[x, 246], [x, 286]], 21);
  },
  eyeball(p, m) {
    for (const [a, b, d] of [[78, 34, 26], [98, 72, 72], [128, 128, 124], [158, 184, 180], [178, 224, 230]]) {
      const y = 60 + Math.abs(d - 128) * 0.45;
      p.bend(m.skin, [[a, 128], [b, 98], [d, y]], 8);
      p.oval("#fff6df", d, y - 4, 11, 11, { line: 3 });
      p.oval(INK, d + 2, y - 4, 4, 5, { line: 0 });
    }
    p.oval(m.skin, 128, 176, 74, 68);
    p.oval("#fff6df", 134, 158, 31, 27);
    p.oval("#b3432f", 138, 158, 16, 17, { line: 3 });
    p.oval(INK, 139, 158, 6, 10, { line: 0 });
    p.poly("#5b1f24", [[78, 200], [128, 212], [182, 198], [164, 230], [98, 232]], { soft: 9 });
    for (const x of [96, 114, 132, 150, 166]) fang(p, x, 208, -0.9);
    stalk(p, 242);
  },
  ooze,
  swarm(p, m) {
    const roll = dice(11 + m.style);
    for (let i = 0; i < 26; i++) {
      const t = roll() * Math.PI * 2;
      const far = Math.sqrt(roll());
      const x = 128 + Math.cos(t) * far * 96;
      const y = 196 + Math.sin(t) * far * 82;
      for (const s of [-1, 1]) p.oval(m.trim, x + s * 9, y - 5, 10, 5, { line: 2, turn: s * 0.5 });
      p.oval(m.skin, x, y, 8, 10, { line: 3 });
      p.oval("#ffd75e", x + 2, y - 3, 2.4, 2.4, { line: 0 });
    }
  },
  tree: plant,
  vine(p, m) {
    for (const [a, b, d] of [[[120, 280], [30, 210], [66, 120]], [[134, 280], [240, 214], [186, 104]], [[126, 280], [90, 150], [138, 60]], [[116, 284], [20, 280], [16, 220]], [[140, 284], [236, 284], [242, 212]]]) p.bend(m.skin, [a, b, d], 13);
    for (const [x, y, t] of [[66, 112, 0.5], [190, 98, -0.5], [54, 178, 0.9], [204, 172, -0.9], [16, 214, 0.2], [242, 206, -0.2], [104, 160, 0.6], [100, 244, 0.6], [164, 240, -0.6]]) p.oval("#7fa84a", x, y, 11, 21, { turn: t });
    p.poly("#b5385a", [[106, 62], [120, 24], [138, 48], [158, 24], [170, 62], [140, 86]], { soft: 6 });
    for (const x of [124, 138, 152]) fang(p, x, 56, -0.9);
  },
  mushroom(p, m) {
    p.poly("#e6d9bd", [[98, 150], [158, 150], [172, 280], [152, FOOT], [104, FOOT], [84, 280]], { soft: 18 });
    p.limb("#e6d9bd", [[96, 202], [54, 216], [48, 248]], 13);
    p.limb("#e6d9bd", [[160, 202], [204, 216], [210, 248]], 13);
    p.poly(m.skin, [[22, 158], [44, 88], [128, 44], [212, 88], [234, 158], [128, 174]], { soft: 28 });
    for (const [x, y, r] of [[84, 114, 15], [138, 84, 18], [180, 124, 13]]) p.oval("#fff3dc", x, y, r, r * 0.8, { line: 3 });
    for (const x of [118, 144]) p.oval(INK, x, 198, 5, 8, { line: 0 });
    p.line([[118, 224], [146, 224]], 4);
  },
  flame(p, m) {
    p.poly(m.skin, [[56, FOOT], [36, 220], [66, 156], [70, 196], [98, 130], [90, 62], [146, 116], [152, 160], [178, 112], [190, 172], [220, 218], [204, FOOT]], { soft: 14 });
    p.poly("#ffc43d", [[82, FOOT], [72, 238], [104, 190], [124, 140], [150, 200], [184, 236], [176, FOOT]], { soft: 14, line: 0 });
    p.poly("#fff3b0", [[104, FOOT], [100, 258], [126, 220], [154, 258], [150, FOOT]], { soft: 12, line: 0 });
    for (const x of [112, 148]) p.poly(INK, [[x - 10, 204], [x + 10, 208], [x + 4, 222], [x - 8, 218]], { soft: 3, line: 0 });
  },
  cloud(p, m) {
    for (const [x, y, r] of [[58, 206, 34], [204, 200, 36], [90, 150, 44], [170, 146, 48], [128, 116, 46], [130, 200, 62]]) p.oval(m.skin, x, y, r, r * 0.86);
    p.oval(m.skin, 130, 176, 74, 52, { line: 0 });
    for (const [x, y, w] of [[70, 262, 44], [150, 274, 60], [206, 254, 26]]) p.oval(m.skin, x, y, w, 9);
    for (const line of [[[84, 192], [104, 204], [128, 198]], [[152, 214], [176, 218], [196, 206]], [[96, 118], [112, 106], [130, 104]]]) p.line(line, 3);
    for (const x of [112, 152]) p.oval("#fff6df", x, 160, 10, 12, { line: 3 });
    for (const x of [115, 155]) p.oval(INK, x, 162, 4, 6, { line: 0 });
  },
  whirl(p, m) {
    for (const [y, r] of [[286, 22], [262, 36], [232, 54], [196, 72], [156, 88], [112, 98]]) p.oval(m.skin, 128 + Math.sin(y) * 9, y, r, r * 0.27);
    p.oval("#e8f0f6", 128, 100, 64, 13, { line: 3 });
    for (const x of [106, 152]) p.oval("#fff6df", x, 176, 11, 13, { line: 3 });
    for (const x of [108, 154]) p.oval(INK, x, 177, 4, 6, { line: 0 });
  },
  wave(p, m) {
    p.poly(m.skin, [[26, FOOT], [30, 216], [66, 128], [138, 66], [206, 78], [234, 130], [204, 122], [184, 134], [182, 176], [204, 230], [214, FOOT]], { soft: 24 });
    p.bend("#d8f1fa", [[58, 262], [66, 150], [150, 96]], 8);
    p.bend("#d8f1fa", [[104, 270], [100, 190], [150, 146]], 6);
    for (const [x, y] of [[238, 146], [222, 162], [196, 152]]) p.oval("#d8f1fa", x, y, 7, 8, { line: 3 });
    for (const x of [128, 158]) p.oval(INK, x, 206, 6, 9, { line: 0 });
  },
  rock(p, m) {
    p.poly(m.skin, [[74, 214], [120, 206], [116, FOOT], [58, FOOT]], { soft: 4 });
    p.poly(m.skin, [[140, 206], [184, 214], [200, FOOT], [142, FOOT]], { soft: 4 });
    p.poly(m.skin, [[62, 126], [110, 94], [170, 98], [202, 138], [180, 226], [82, 226]], { soft: 4 });
    p.poly(m.skin, [[60, 134], [18, 156], [10, 232], [44, 246], [64, 188]], { soft: 4 });
    p.poly(m.skin, [[200, 140], [240, 160], [250, 232], [214, 248], [192, 190]], { soft: 4 });
    p.poly(m.skin, [[104, 98], [112, 54], [152, 48], [172, 98], [138, 116]], { soft: 4 });
    for (const x of [126, 150]) p.oval("#ffcf5a", x, 82, 6, 5, { line: 3 });
    for (const line of [[[84, 160], [110, 174], [104, 204]], [[160, 126], [150, 158], [170, 176]], [[24, 186], [44, 196]]]) p.line(line, 3);
  },
  object(p, m) {
    p.poly("#7a5a35", [[60, 250], [196, 250], [212, FOOT], [44, FOOT]], { soft: 4 });
    p.poly(m.skin, [[72, 122], [184, 122], [184, 252], [72, 252]], { soft: 8 });
    p.oval("#ffcf5a", 128, 178, 31, 31);
    p.oval(m.skin, 128, 178, 14, 14, { line: 3 });
    for (let i = 0; i < 8; i++) {
      const t = (i / 8) * Math.PI * 2;
      p.line([[128 + Math.cos(t) * 21, 178 + Math.sin(t) * 21], [128 + Math.cos(t) * 40, 178 + Math.sin(t) * 40]], 7);
    }
    for (const [x, y] of [[84, 134], [172, 134], [84, 240], [172, 240]]) p.oval(STEEL, x, y, 5, 5, { line: 2.5 });
  },
};

function spider(p, m) {
  for (const s of [-1, 1]) {
    for (const [knee, foot] of [[58, 92], [74, 116], [48, 60]]) {
      p.limb(m.skin, [[128 + s * 26, 216], [128 + s * (knee + 18), 130 + knee / 2]], 8);
      p.limb(m.skin, [[128 + s * (knee + 18), 130 + knee / 2], [128 + s * Math.min(foot, 112), 290]], 7);
    }
  }
  p.oval(m.skin, 112, 190, 54, 48);
  p.poly(m.trim, [[112, 156], [126, 184], [112, 214], [98, 184]], { soft: 3, line: 3 });
  p.oval(m.skin, 160, 226, 33, 29);
  for (const [x, y, r] of [[156, 216, 5], [174, 214, 6], [164, 228, 4], [180, 228, 4]]) p.oval("#ff5a46", x, y, r, r, { line: 2 });
  p.poly("#fff6df", [[164, 246], [168, 266], [174, 246]], { soft: 1, line: 3 });
  p.poly("#fff6df", [[178, 244], [184, 262], [188, 242]], { soft: 1, line: 3 });
}

function ooze(p, m) {
  p.poly(m.coat ? m.skin : m.trim, [[34, FOOT], [44, 230], [80, 190], [108, 150], [150, 158], [178, 196], [214, 236], [224, FOOT]], { soft: 22 });
  p.oval("#ffffff55", 104, 196, 14, 22, { line: 0, turn: 0.5 });
  for (const [x, y, r] of [[142, 208, 13], [170, 232, 9], [118, 244, 8]]) {
    p.oval("#fff8e0", x, y, r);
    p.oval(INK, x + 3, y, r / 2.6, r / 2.6, { line: 0 });
  }
}

function winged(p, m) {
  const hide = m.cloth;
  const wing = (fill, dx) =>
    p.poly(fill, [[118 + dx, 186], [96 + dx, 96], [58 + dx, 34], [28 + dx, 74], [2 + dx, 138], [30 + dx, 130], [46 + dx, 164], [70 + dx, 150], [84 + dx, 188]], { soft: 4 });
  wing("#00000055", 34);
  wing(m.trim, 34);
  p.limb(hide, [[84, 236], [20, 262], [14, 206]], 13);
  p.poly(m.trim, [[14, 214], [-4, 192], [16, 176], [30, 196]], { soft: 3 });
  p.limb(hide, [[88, 226], [76, 256], [84, 286]], 21);
  p.poly(hide, [[64, 232], [82, 186], [140, 168], [186, 190], [180, 238], [120, 256]], { soft: 24 });
  p.poly("#ecd9a8", [[112, 250], [178, 236], [184, 204], [160, 226]], { soft: 8, line: 3 });
  p.limb(hide, [[156, 226], [150, 258], [164, 286]], 21);
  p.limb(hide, [[160, 200], [206, 186], [188, 134]], 31);
  for (const [x, y] of [[166, 140], [172, 162], [154, 178]]) p.poly(m.trim, [[x, y - 9], [x - 17, y - 3], [x, y + 10]], { soft: 1, line: 3 });
  p.limb("#e8dcc0", [[178, 104], [152, 96], [146, 70]], 7);
  p.poly(hide, [[164, 130], [172, 98], [204, 92], [250, 114], [250, 130], [214, 136], [240, 146], [204, 154], [174, 150]], { soft: 5 });
  p.oval("#ffd75e", 204, 112, 6, 5, { line: 3 });
  for (const x of [222, 234]) p.poly("#fff6df", [[x, 132], [x + 4, 142], [x + 8, 131]], { soft: 1, line: 2.5 });
  wing(m.trim, 0);
  for (const [x, y] of [[4, 136], [46, 162], [84, 184]]) p.line([[60, 40], [x, y]], 3);
}

function plant(p, m) {
  for (const [a, b, d] of [[96, 40, 88], [158, 220, 84], [110, 66, 44], [146, 188, 40]]) p.limb("#4c7440", [[128, 190], [(a + b) / 2, 150], [b, d]], 10);
  for (const [x, y] of [[40, 84], [220, 80], [66, 42], [188, 38]]) p.oval("#7fa84a", x, y, 19, 13, { turn: x < 128 ? 0.6 : -0.6 });
  p.poly("#6d5236", [[96, 120], [160, 120], [168, 240], [196, FOOT], [150, 282], [128, FOOT], [104, 282], [62, FOOT], [88, 240]], { soft: 8 });
  p.oval("#ffd75e", 120, 164, 7, 9);
  p.oval("#ffd75e", 148, 164, 7, 9);
  p.poly(INK, [[112, 192], [134, 200], [156, 192], [148, 214], [120, 214]], { soft: 4, line: 0 });
}

/** The clear rod that holds up a flier's picture. */
function stalk(p, from) {
  p.line([[128, from], [128, FOOT]], 9, "#cfdbe2");
}

/** A clockwork body on thin legs: one solid, one big eye, and arms. */
function cog(p, m, points, legs) {
  for (const x of legs) {
    p.limb("#8a8f98", [[128 + (x - 128) * 0.5, 210], [x, 284]], 9);
    p.poly("#5b4a2e", [[x - 11, 280], [x + 13, 280], [x + 17, FOOT], [x - 13, FOOT]], { soft: 3 });
  }
  for (const s of [-1, 1]) {
    p.poly("#e6edf2", [[128 + s * 44, 120], [128 + s * 92, 74], [128 + s * 100, 104], [128 + s * 56, 146]], { soft: 6 });
    p.limb("#8a8f98", [[128 + s * 54, 164], [128 + s * 92, 176], [128 + s * 84, 214]], 9);
    p.oval(m.skin, 128 + s * 84, 217, 11);
  }
  p.poly(m.skin, points, { soft: points.length === 8 ? 26 : 7, line: 5 });
  p.oval("#fff6df", 134, 146, 25, 23);
  p.oval("#3f6fa3", 138, 146, 12, 13, { line: 3 });
  p.oval(INK, 139, 146, 5, 6, { line: 0 });
  p.line([[116, 186], [146, 186]], 4);
}
const COGS = {
  "cog-ball": (p, m) => cog(p, m, [[100, 90], [156, 90], [194, 126], [194, 178], [156, 214], [100, 214], [62, 178], [62, 126]], [102, 154]),
  "cog-box": (p, m) => cog(p, m, [[70, 88], [186, 88], [186, 214], [70, 214]], [92, 164]),
  "cog-wedge": (p, m) => cog(p, m, [[48, 96], [208, 96], [128, 238]], [80, 128, 176]),
  "cog-star": (p, m) => cog(p, m, [[128, 62], [154, 112], [214, 118], [170, 158], [188, 218], [128, 188], [68, 218], [86, 158], [42, 118], [102, 112]], [64, 104, 152, 192]),
};

const DRAW = {
  ...COGS,
  ...CREATURES,
  person,
  golem: person,
  ghost: (p, m) => person(p, m, "ghost"),
  snakefolk: (p, m) => person(p, m, "snake"),
  horsefolk: (p, m) => person(p, m, "horse"),
};

function canvas() {
  const el = document.createElement("canvas");
  el.width = W * SHARP;
  el.height = H * SHARP;
  const c = el.getContext("2d");
  c.scale(SHARP, SHARP);
  return [el, c];
}

function silhouette(figure, colour) {
  const [el, c] = canvas();
  c.drawImage(figure, 0, 0, W, H);
  c.globalCompositeOperation = "source-in";
  c.fillStyle = colour;
  c.fillRect(0, 0, W, H);
  return el;
}

function splatter(c, seed) {
  const roll = dice(seed);
  c.globalCompositeOperation = "source-atop";
  c.fillStyle = "#b3121bd0";
  for (let i = 0; i < 5; i++) {
    const x = 78 + roll() * 110;
    const y = 90 + roll() * 150;
    const r = 7 + roll() * 11;
    for (let j = 0; j < 7; j++) {
      const turn = roll() * Math.PI * 2;
      const far = j ? r * (0.7 + roll() * 1.5) : 0;
      c.beginPath();
      c.arc(x + Math.cos(turn) * far, y + Math.sin(turn) * far, j ? r * (0.15 + roll() * 0.35) : r, 0, Math.PI * 2);
      c.fill();
    }
  }
  c.globalCompositeOperation = "source-over";
}

/** A creature with no known shape: its initials on a plain counter. */
function counter(p, { letters, side }) {
  p.poly(side === "pc" ? "#cfe0f2" : "#f0d5c8", [[52, 96], [204, 96], [204, FOOT], [52, FOOT]], { soft: 18, line: 6 });
  p.c.fillStyle = INK;
  p.c.textAlign = "center";
  p.c.font = `900 ${letters.length > 2 ? 58 : 82}px Georgia, serif`;
  p.c.fillText(letters, 128, 222);
}

/** The figure alone, small and quick, as text: do two recipes look the same? */
export function sketch(recipe) {
  const small = document.createElement("canvas");
  small.width = Math.round(W / 2);
  small.height = Math.round(H / 2);
  const c = small.getContext("2d", { willReadFrequently: true });
  c.scale(0.5, 0.5);
  c.translate(PAD, TOP);
  (DRAW[recipe.shape] || counter)(pen(c), recipe);
  return small.toDataURL();
}

/** The printed face, and the plain card of the same outline that sits behind it. */
export function paintMini(recipe, { bloodied = false } = {}) {
  const [figure, f] = canvas();
  f.translate(PAD, TOP);
  (DRAW[recipe.shape] || counter)(pen(f), recipe);
  if (bloodied) splatter(f, seedOf(JSON.stringify(recipe)));

  const [card, c] = canvas();
  // A skin a power gave may hide under armor and helm, so the edge of the paper has it too.
  const white = silhouette(figure, COATS[recipe.coat] || "#fbf7ec");
  for (let i = 0; i < 28; i++) {
    const turn = (i / 28) * Math.PI * 2;
    c.drawImage(white, Math.cos(turn) * EDGE, Math.sin(turn) * EDGE, W, H);
  }
  // The tab that goes down into the base. It starts below the feet, or it shows
  // as a strip between the legs of anything on four.
  c.fillStyle = "#fbf7ec";
  c.fillRect(PAD + 76, TOP + FOOT + 8, 104, H);
  const blank = silhouette(card, "#e9e2d0");
  c.drawImage(figure, 0, 0, W, H);
  return { face: card, blank };
}
