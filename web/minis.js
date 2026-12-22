/**
 * Paper minis: a creature's picture, painted from a recipe.
 *
 * A recipe is plain words (`{body, armour, held, shield, ...}`), and a picture is
 * layers painted back to front in one fixed frame. The white cut edge goes round the
 * finished stack, so the parts read as one piece of card.
 *
 * **`recipeFor` guesses.** The wire sends no gear yet, so the parts come from the class
 * word, the creature kind and the role. When `ActorDTO` carries a recipe, that function
 * goes and nothing below it changes.
 *
 * No Three.js here: this file only makes canvases.
 */

/** Figures are drawn round x = 128 with their feet on `FOOT`. */
const FOOT = 296;
/** Room round that for a raised axe, a tall hat and the white border. */
const PAD = 26;
const TOP = 16;
const W = 256 + PAD * 2;
const H = 320 + TOP;
/** Drawn at this many canvas pixels per unit. */
const SHARP = 2;
/** How wide the white border is, in frame units. */
const EDGE = 7;
const INK = "#241c1a";

export const MINI_ASPECT = W / H;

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

const SKIN = ["#f0c9a0", "#d9a273", "#b97a4c", "#8a5636", "#5e3a26"];
const HAIR = ["#2b211d", "#5b3620", "#a5602a", "#d9b25a", "#8d8d92", "#7b2b22"];
const CLOTH = ["#3f6fa3", "#8c3b3b", "#4d7a4a", "#6d4b8f", "#b3812f", "#2f7f7d"];
const HIDE = ["#8f9a55", "#9b7b4f", "#6f8a78", "#a06a4a", "#7d7388"];
const FUR = ["#7a5a3c", "#5d5a5a", "#a57c4a", "#463a36", "#8a8273"];

const CLASS_KIT = {
  fighter: { armour: "scale", held: "sword", shield: true },
  paladin: { armour: "plate", held: "sword", shield: true },
  cleric: { armour: "chain", held: "mace", shield: true },
  warlord: { armour: "chain", held: "axe", shield: true },
  ranger: { armour: "leather", held: "bow", hood: true },
  rogue: { armour: "leather", held: "dagger", hood: true },
  wizard: { armour: "cloth", held: "staff", hat: true, beard: true },
  warlock: { armour: "cloth", held: "staff", hood: true },
  sorcerer: { armour: "cloth", held: "staff" },
  barbarian: { armour: "hide", held: "axe" },
};

const ROLE_KIT = {
  soldier: { armour: "chain", held: "spear", shield: true },
  brute: { armour: "hide", held: "axe" },
  skirmisher: { armour: "leather", held: "sword" },
  lurker: { armour: "leather", held: "dagger", hood: true },
  artillery: { armour: "leather", held: "bow" },
  controller: { armour: "cloth", held: "staff", hood: true },
};

const BODIES = [
  [/spider|insect/, "spider"],
  [/ooze|swarm/, "ooze"],
  [/dragon/, "winged"],
  [/beast|mount/, "beast"],
  [/plant/, "plant"],
];

export function recipeFor(actor) {
  const roll = dice(seedOf(`${actor.label}|${actor.id}`));
  const pick = (list) => list[Math.floor(roll() * list.length)];
  const look = { hair: pick(HAIR), cloth: pick(CLOTH), trim: pick(CLOTH), style: Math.floor(roll() * 3) };

  if (actor.side === "pc") {
    const word = String(actor.label || "").toLowerCase().match(/[a-z]+/g) || [];
    const kit = CLASS_KIT[word.find((w) => CLASS_KIT[w])] || ROLE_KIT.skirmisher;
    return { body: "person", skin: pick(SKIN), ...look, beard: roll() < 0.25, ...kit };
  }
  const kind = String(actor.mtype || "");
  const shaped = BODIES.find(([re]) => re.test(kind));
  if (shaped) return { body: shaped[1], skin: pick(FUR), ...look };

  const kit = ROLE_KIT[actor.role] || ROLE_KIT.skirmisher;
  if (/undead/.test(kind)) return { body: "person", ...look, skin: "#ddd6bd", bones: true, ...kit };
  if (/construct|animate/.test(kind)) {
    return { body: "person", ...look, skin: "#8d9096", blocky: true, armour: "plate", held: "fist" };
  }
  if (/demon|devil/.test(kind)) {
    return { body: "person", ...look, skin: "#b5473a", horns: true, tail: true, ...kit };
  }
  if (/human/.test(kind) && !/humanoid/.test(kind)) {
    return { body: "person", ...look, skin: pick(SKIN), ...kit };
  }
  return { body: "person", ...look, skin: pick(HIDE), brutish: true, ...kit };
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

/** Each is drawn with the grip at the origin and the business end up. */
const WEAPONS = {
  sword(p) {
    p.poly(STEEL, [[-7, -14], [-6, -96], [0, -112], [7, -96], [7, -14]], { soft: 2 });
    p.line([[0, -20], [0, -92]], 2, "#8d959f");
    p.poly("#c79a3b", [[-19, -16], [19, -16], [19, -7], [-19, -7]], { soft: 3 });
    p.limb(WOOD, [[0, -4], [0, 12]], 5);
  },
  dagger(p) {
    p.poly(STEEL, [[-6, -10], [-5, -46], [0, -60], [6, -46], [6, -10]], { soft: 2 });
    p.poly("#c79a3b", [[-13, -12], [13, -12], [13, -5], [-13, -5]], { soft: 2 });
  },
  axe(p) {
    p.limb(WOOD, [[0, 44], [0, -92]], 7);
    p.poly(STEEL, [[2, -92], [30, -108], [44, -78], [30, -46], [2, -62]], { soft: 8 });
    p.line([[33, -98], [38, -78], [32, -56]], 2, "#8d959f");
  },
  mace(p) {
    p.limb(WOOD, [[0, 24], [0, -56]], 7);
    p.oval(STEEL, 0, -70, 19);
    p.line([[-12, -70], [12, -70]], 3);
    p.line([[0, -84], [0, -57]], 3);
  },
  spear(p) {
    p.limb(WOOD, [[0, 92], [0, -112]], 6);
    p.poly(STEEL, [[-10, -108], [0, -146], [10, -108], [0, -98]], { soft: 2 });
  },
  staff(p) {
    p.limb(WOOD, [[0, 92], [0, -92]], 7);
    p.oval("#7fd4e8", 0, -106, 15);
    p.oval("#e6fbff", -5, -111, 4, 4, { line: 0 });
  },
  bow(p) {
    p.line([[-10, -78], [-10, 78]], 2.5);
    p.c.beginPath();
    p.c.moveTo(-10, -78);
    p.c.quadraticCurveTo(38, 0, -10, 78);
    p.c.strokeStyle = INK;
    p.c.lineWidth = 13;
    p.c.stroke();
    p.c.strokeStyle = WOOD;
    p.c.lineWidth = 6;
    p.c.stroke();
  },
  fist() {},
};

function person(p, m) {
  const robe = m.armour === "cloth";
  const metal = METAL[m.armour];
  const top = metal || (m.armour === "leather" ? "#8b5e3a" : m.armour === "hide" ? "#9c8052" : m.cloth);
  const wide = m.blocky ? 16 : m.brutish ? 9 : m.armour === "plate" ? 6 : 0;
  const L = 98 - wide;
  const R = 156 + wide;

  if (m.tail) p.limb(m.skin, [[112, 226], [44, 262], [52, 204]], 8);
  if (!m.blocky && !m.bones) {
    p.poly(m.trim, [[L + 6, 116], [R - 6, 116], [R + 14, 268], [128, 256], [L - 24, 270]], { soft: 12 });
  }

  // Off arm, behind the body.
  p.limb(metal || m.skin, [[L + 6, 132], [L - 20, 158], [L - 8, 188]], 17);

  if (robe) {
    p.poly(m.cloth, [[L + 4, 120], [R - 4, 120], [R + 14, FOOT], [L - 14, FOOT]], { soft: 10 });
    p.line([[128, 200], [124, FOOT - 6]], 3);
    p.line([[146, 210], [152, FOOT - 8]], 2);
  } else {
    const leg = m.bones ? m.skin : metal && m.armour === "plate" ? metal : "#5a4a42";
    p.limb(leg, [[116 - wide / 2, 200], [108 - wide, 276]], m.bones ? 9 : 21 + wide / 2);
    p.limb(leg, [[142 + wide / 2, 200], [152 + wide, 276]], m.bones ? 9 : 21 + wide / 2);
    const boot = m.blocky ? m.skin : "#3d2c24";
    p.poly(boot, [[92 - wide, 268], [122 - wide, 268], [128 - wide, FOOT], [90 - wide, FOOT]]);
    p.poly(boot, [[138 + wide, 268], [168 + wide, 268], [180 + wide, FOOT], [138 + wide, FOOT]]);
    p.poly(top, [[L, 118], [R, 118], [R - 6, 216], [L + 6, 216]], { soft: m.blocky ? 4 : 12 });
  }

  if (m.bones && !metal && !robe) {
    for (const y of [138, 154, 170]) p.line([[L + 12, y], [R - 12, y]], 5, m.skin);
  } else if (m.armour === "scale") {
    for (let y = 136; y < 204; y += 15) {
      for (let x = L + 14 + (y % 2) * 8; x < R - 8; x += 16) {
        p.c.beginPath();
        p.c.arc(x, y, 8, 0, Math.PI);
        p.c.strokeStyle = INK;
        p.c.lineWidth = 2;
        p.c.stroke();
      }
    }
  } else if (m.armour === "chain") {
    p.poly(m.cloth, [[114, 128], [144, 128], [146, 232], [112, 232]], { soft: 4, line: 3 });
  } else if (m.armour === "plate") {
    p.line([[128, 128], [128, 200]], 3);
    p.line([[L + 10, 172], [128, 184], [R - 10, 172]], 3);
  } else if (m.armour === "leather") {
    p.line([[L + 8, 130], [R - 10, 196]], 8);
    p.line([[L + 8, 130], [R - 10, 196]], 4, "#c08b55");
  } else if (m.armour === "hide") {
    p.poly("#c9b48a", [[L - 6, 114], [R + 6, 114], [R - 4, 138], [140, 130], [126, 144], [112, 130], [L + 2, 138]], { soft: 4 });
  }
  p.poly("#4a3226", [[L + 5, 194], [R - 5, 194], [R - 5, 206], [L + 5, 206]], { soft: 2, line: 3 });
  p.poly("#d9ad4a", [[120, 192], [136, 192], [136, 208], [120, 208]], { soft: 2, line: 3 });

  head(p, m);

  if (m.shield) {
    p.poly(m.trim, [[58, 150], [84, 142], [110, 150], [108, 192], [84, 222], [60, 192]], { soft: 8, line: 5 });
    p.poly(STEEL, [[78, 156], [90, 156], [90, 206], [84, 212], [78, 206]], { soft: 2, line: 0 });
    p.oval("#d9ad4a", 84, 178, 9, 9, { line: 3 });
  }

  // Weapon, then the hand over its grip.
  const hand = [190 + wide / 2, 176];
  p.c.save();
  p.c.translate(...hand);
  p.c.rotate(m.held === "bow" ? 0.06 : m.held === "staff" || m.held === "spear" ? 0.08 : 0.3);
  (WEAPONS[m.held] || WEAPONS.sword)(p);
  p.c.restore();
  p.limb(metal || (robe ? m.cloth : m.bones ? m.skin : top), [[R - 6, 132], [R + 22, 150], hand], m.bones ? 9 : 17 + wide / 2);
  p.oval(m.skin, ...hand, m.blocky ? 17 : 11);
  if (metal && !m.blocky) p.oval(metal, R - 2, 126, 17, 14);
}

function head(p, m) {
  const x = 130;
  const y = 82;
  if (m.blocky) {
    p.poly(m.skin, [[100, 52], [160, 52], [160, 112], [100, 112]], { soft: 6 });
    p.poly("#ffcf5a", [[122, 74], [154, 74], [154, 84], [122, 84]], { soft: 2, line: 3 });
    return;
  }
  if (m.horns) {
    p.limb("#e8dcc0", [[108, 62], [88, 44], [96, 22]], 8);
    p.limb("#e8dcc0", [[152, 62], [174, 44], [166, 22]], 8);
  }
  if (m.brutish) {
    p.poly(m.skin, [[106, 74], [78, 60], [104, 94]], { soft: 3 });
    p.poly(m.skin, [[156, 74], [182, 60], [158, 94]], { soft: 3 });
  }
  if (!m.hood && !m.bones && m.style === 2) p.oval(m.hair, x - 8, y + 6, 36, 40);

  p.oval(m.skin, x, y, 31, 34);

  if (m.bones) {
    p.oval(INK, x + 1, y - 2, 8, 10, { line: 0 });
    p.oval(INK, x + 21, y - 2, 7, 9, { line: 0 });
    p.line([[x + 2, y + 20], [x + 24, y + 20]], 3);
    for (const dx of [6, 13, 20]) p.line([[x + dx, y + 15], [x + dx, y + 25]], 2.5);
  } else {
    p.oval(INK, x + 5, y, 3.6, 5, { line: 0 });
    p.oval(INK, x + 21, y, 3.4, 5, { line: 0 });
    p.line([[x - 1, y - 11], [x + 10, y - 9]], 3.5);
    p.line([[x + 17, y - 9], [x + 26, y - 11]], 3.5);
    p.line([[x + 14, y + 3], [x + 18, y + 10]], 2.5);
    p.line([[x + 7, y + 19], [x + 20, y + 18]], 3);
    if (m.brutish) {
      p.poly("#fff6df", [[x + 3, y + 20], [x + 6, y + 8], [x + 10, y + 20]], { soft: 1, line: 2.5 });
      p.poly("#fff6df", [[x + 18, y + 19], [x + 22, y + 8], [x + 25, y + 19]], { soft: 1, line: 2.5 });
    }
  }
  if (m.beard) {
    p.poly(m.hair, [[x - 14, y + 12], [x + 6, y + 16], [x + 28, y + 12], [x + 20, y + 46], [x + 8, y + 58], [x - 8, y + 42]], { soft: 7 });
  }

  if (m.hat) {
    p.poly(m.cloth, [[x - 26, y - 20], [x - 4, y - 58], [x - 30, y - 78], [x + 14, y - 66], [x + 28, y - 20]], { soft: 6 });
    p.oval(m.cloth, x, y - 18, 46, 10);
  } else if (m.hood) {
    p.poly(m.trim, [[x - 8, y + 40], [x - 40, y + 30], [x - 40, y - 20], [x - 6, y - 48], [x + 30, y - 32], [x + 32, y - 14], [x + 4, y - 20], [x - 12, y + 4]], { soft: 12 });
  } else if (m.armour === "plate" || (m.armour === "chain" && m.shield)) {
    p.poly(STEEL, [[x - 34, y + 8], [x - 33, y - 30], [x, y - 44], [x + 32, y - 28], [x + 33, y - 12], [x - 8, y - 12], [x - 12, y + 22]], { soft: 12 });
    p.line([[x - 32, y - 14], [x + 32, y - 14]], 3);
  } else if (!m.bones && !(m.brutish && m.style === 0)) {
    p.poly(m.hair, [[x - 34, y + 10], [x - 34, y - 26], [x - 4, y - 44], [x + 32, y - 28], [x + 32, y - 12], [x + 12, y - 20], [x - 14, y - 10], [x - 20, y + 14]], { soft: 9 });
  }
}

function beast(p, m) {
  p.limb(m.skin, [[52, 190], [18, 170], [26, 128]], 12);
  for (const x of [72, 168]) p.limb(m.skin, [[x, 210], [x - 8, 250], [x + 2, 288]], 17);
  p.oval(m.skin, 122, 194, 78, 44);
  for (const x of [92, 190]) p.limb(m.skin, [[x, 212], [x + 6, 250], [x + 4, 288]], 19);
  p.poly(m.trim === m.skin ? INK : "#00000030", [[60, 168], [120, 148], [180, 160], [150, 172], [90, 176]], { soft: 8, line: 0 });
  p.poly(m.skin, [[152, 186], [158, 128], [196, 112], [214, 150], [200, 200]], { soft: 14 });
  p.poly(m.skin, [[172, 122], [170, 84], [192, 112]], { soft: 3 });
  p.poly(m.skin, [[194, 114], [204, 82], [212, 120]], { soft: 3 });
  p.poly(m.skin, [[176, 116], [212, 112], [246, 144], [240, 162], [196, 168], [172, 150]], { soft: 11 });
  p.oval(INK, 242, 146, 6, 5, { line: 0 });
  p.oval("#ffd75e", 206, 132, 5, 5, { line: 3 });
  p.line([[238, 160], [208, 158]], 3);
  p.poly("#fff6df", [[222, 158], [226, 170], [231, 158]], { soft: 1, line: 2.5 });
}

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
  p.poly(m.trim, [[34, FOOT], [44, 230], [80, 190], [108, 150], [150, 158], [178, 196], [214, 236], [224, FOOT]], { soft: 22 });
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

const DRAW = { person, beast, spider, ooze, winged, plant };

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

/** The printed face, and the plain card of the same outline that sits behind it. */
export function paintMini(recipe, { bloodied = false } = {}) {
  const [figure, f] = canvas();
  f.translate(PAD, TOP);
  (DRAW[recipe.body] || person)(pen(f), recipe);
  if (bloodied) splatter(f, seedOf(JSON.stringify(recipe)));

  const [card, c] = canvas();
  const white = silhouette(figure, "#fbf7ec");
  for (let i = 0; i < 28; i++) {
    const turn = (i / 28) * Math.PI * 2;
    c.drawImage(white, Math.cos(turn) * EDGE, Math.sin(turn) * EDGE, W, H);
  }
  // The tab that goes down into the base.
  c.fillStyle = "#fbf7ec";
  c.fillRect(PAD + 76, TOP + FOOT - 8, 104, H);
  const blank = silhouette(card, "#e9e2d0");
  c.drawImage(figure, 0, 0, W, H);
  return { face: card, blank };
}
