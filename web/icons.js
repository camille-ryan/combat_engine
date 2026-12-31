/**
 * The pictures on the action bar. Original, and drawn from what a thing does.
 *
 * `dealGlyphs(powers, held)` finds each power its own picture from its keywords, its words
 * and the weapon in hand, and `powerIcon` draws one; `actionIcon(kind)` is for everything
 * that is not a power. The colour behind is the kind of damage.
 */

const NS = "http://www.w3.org/2000/svg";

/** Strokes in a 48 box. One starting with "!" is filled in, and with "-" is a dark hole in that. */
const GLYPHS = {
  door: ["M8 40 V8 H30 V40", "!M30 8 L42 13 V45 L30 40 Z", "-M33 25 H36 V29 H33 Z", "M5 40 H30"],
  lock: ["M16 23 V16 C16 6 32 6 32 16 V23", "!M11 22 H37 V41 H11 Z", "-M22 28 H26 V36 H22 Z"],
  sword: ["!M40 8 L38 17 L22 33 L15 26 L31 10 Z", "M12 24 L24 36", "M17 31 L9 39"],
  dagger: ["!M35 13 L33 20 L24 29 L19 24 L28 15 Z", "M15 23 L25 33", "M19 29 L13 35"],
  axe: ["M16 38 L30 12", "!M27 10 C38 8 42 18 36 26 L24 20 Z"],
  hammer: ["M16 38 L28 18", "!M20 12 L36 20 L32 28 L16 20 Z"],
  spear: ["M12 38 L30 18", "!M38 9 L35 22 L26 14 Z"],
  staff: ["M14 39 L30 15", "M34 11 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0"],
  flail: ["M12 38 L22 24", "M22 24 C24 14 30 14 32 20", "!M33 27 m-7 0 a7 7 0 1 0 14 0 a7 7 0 1 0 -14 0"],
  bow: ["M16 8 C38 12 38 36 16 40", "M16 8 L16 40", "M9 24 L38 24", "M38 24 L32 19 M38 24 L32 29"],
  fist: ["!M13 20 h20 a4 4 0 0 1 4 4 v6 a8 8 0 0 1 -8 8 h-9 a8 8 0 0 1 -8 -8 z", "M18 20 v-6 M24 20 v-7 M30 20 v-6"],
  shield: ["M24 8 L38 13 V24 C38 32 31 38 24 41 C17 38 10 32 10 24 V13 Z"],
  burst: ["!M24 7 L28 18 L40 14 L32 24 L41 33 L29 31 L24 42 L19 31 L7 33 L16 24 L8 14 L20 18 Z"],
  cone: ["!M9 24 L38 9 C43 19 43 29 38 39 Z"],
  bolt: ["!M33 16 m-8 0 a8 8 0 1 0 16 0 a8 8 0 1 0 -16 0", "M22 22 L9 35 M26 28 L18 38 M18 17 L9 24"],
  heart: ["!M24 40 C6 27 9 12 18 12 C22 12 24 16 24 18 C24 16 26 12 30 12 C39 12 42 27 24 40 Z"],
  swirl: ["M24 24 C24 19 31 19 31 25 C31 33 17 33 17 23 C17 11 38 11 38 26 C38 36 29 41 21 40"],
  rise: ["M12 25 L24 13 L36 25", "M12 37 L24 25 L36 37"],
  boot: ["!M17 8 H29 V26 C37 27 40 30 40 37 H17 Z"],
  run: ["!M23 10 H33 V25 C40 26 42 29 42 35 H23 Z", "M7 15 H17 M5 24 H17 M8 33 H17"],
  ladder: ["M15 6 V42 M33 6 V42 M15 14 H33 M15 24 H33 M15 34 H33"],
  leap: ["M8 34 C12 12 33 12 38 30", "M30 25 L38 32 L43 22", "M6 41 H16 M32 41 H42"],
  step: ["M10 24 H32", "M24 15 L33 24 L24 33", "M39 12 V36"],
  charge: ["M8 24 H28", "!M26 11 L42 24 L26 37 Z"],
  star: ["!M24 7 L29 19 L42 20 L32 28 L35 41 L24 34 L13 41 L16 28 L6 20 L19 19 Z"],
  breath: ["M8 18 H29 C37 18 36 8 29 10", "M8 26 H36 C44 26 42 37 35 34", "M8 34 H22 C29 34 27 43 22 41"],
  clock: ["M24 24 m-15 0 a15 15 0 1 0 30 0 a15 15 0 1 0 -30 0", "M24 14 V24 L31 29"],
  claw: ["M18 9 C18 22 15 32 9 39", "M28 9 C28 22 25 32 19 39", "M38 9 C38 22 35 32 29 39"],
  shove: ["M8 24 H29", "M21 15 L30 24 L21 33", "M36 9 V39 M41 9 V39"],
  haul: ["M40 24 H19", "M27 15 L18 24 L27 33", "!M7 17 H14 V31 H7 Z"],
  mask: ["!M8 15 C18 11 30 11 40 15 C41 28 34 37 30 31 C27 26 21 26 18 31 C14 37 7 28 8 15 Z"],
  eye: ["M6 24 C15 11 33 11 42 24 C33 37 15 37 6 24 Z", "!M24 24 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0"],
  hand: ["!M15 23 H34 V33 C34 39 30 42 25 42 C19 42 15 38 15 33 Z", "M17 25 V14 M23 24 V9 M29 24 V10 M34 26 V15", "M15 33 L8 26"],
  figure: ["!M24 13 m-6 0 a6 6 0 1 0 12 0 a6 6 0 1 0 -12 0", "!M11 40 C11 27 16 22 24 22 C32 22 37 27 37 40 Z"],
  gem: ["!M24 7 L37 20 L24 41 L11 20 Z"],
  wall: ["M8 13 H40 V36 H8 Z", "M8 24 H40 M19 13 V24 M30 13 V24 M14 24 V36 M25 24 V36 M35 24 V36"],
  ring: ["M24 24 m-16 0 a16 16 0 1 0 32 0 a16 16 0 1 0 -32 0", "!M24 24 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0"],
  sun: ["!M24 24 m-7 0 a7 7 0 1 0 14 0 a7 7 0 1 0 -14 0", "M24 7 V11 M24 37 V41 M7 24 H11 M37 24 H41 M12 12 L15 15 M33 33 L36 36 M36 12 L33 15 M15 33 L12 36"],
  stance: ["M24 9 V27", "M12 17 H36", "M24 27 L14 40 M24 27 L34 40"],
  flame: ["!M24 6 C27 15 38 19 37 30 C36 38 30 42 24 42 C17 42 11 37 11 30 C11 24 16 22 16 15 C20 17 21 20 22 22 C25 18 25 12 24 6 Z"],
  flake: ["M24 7 V41 M9 15.5 L39 32.5 M39 15.5 L9 32.5", "M19 9 L24 14 L29 9 M19 39 L24 34 L29 39"],
  zigzag: ["!M28 5 L12 27 H22 L18 43 L37 19 H26 Z"],
  waves: ["M11 17 C15 21 15 27 11 31", "M20 12 C27 19 27 29 20 36", "M30 7 C40 17 40 31 30 41"],
  skull: ["!M24 7 C34 7 40 14 40 22 C40 28 37 31 33 33 V40 H15 V33 C11 31 8 28 8 22 C8 14 14 7 24 7 Z", "-M17 22 m-4 0 a4 4 0 1 0 8 0 a4 4 0 1 0 -8 0", "-M31 22 m-4 0 a4 4 0 1 0 8 0 a4 4 0 1 0 -8 0", "-M24 27 L27 32 H21 Z"],
  drop: ["!M24 6 C32 18 38 25 38 31 C38 38 32 42 24 42 C16 42 10 38 10 31 C10 25 16 18 24 6 Z"],
  drips: ["!M15 8 C20 16 23 20 23 24 C23 29 7 29 7 24 C7 20 10 16 15 8 Z", "!M33 19 C38 27 41 31 41 35 C41 40 25 40 25 35 C25 31 28 27 33 19 Z"],
  orb: ["M24 24 m-16 0 a16 16 0 1 0 32 0 a16 16 0 1 0 -32 0", "!M24 24 m-9 0 a9 9 0 1 0 18 0 a9 9 0 1 0 -18 0"],
  blink: ["M12 30 m-6 0 a6 6 0 1 0 12 0 a6 6 0 1 0 -12 0", "M19 22 L25 17", "!M34 14 m-8 0 a8 8 0 1 0 16 0 a8 8 0 1 0 -16 0"],
  fall: ["!M12 32 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0", "M21 34 H41", "M15 13 C25 9 33 13 34 23", "M27 18 L34 24 L40 16"],
  drag: ["M9 36 C9 20 21 14 36 17", "M28 8 L38 17 L29 26"],
  hook: ["M32 8 V28 C32 41 14 41 14 28", "M7 33 L14 25 L21 33"],
  sparks: ["!M18 7 L21 17 L31 20 L21 23 L18 33 L15 23 L5 20 L15 17 Z", "!M35 25 L37 31 L43 33 L37 35 L35 41 L33 35 L27 33 L33 31 Z"],
  chain: ["M20 16 H13 a8 8 0 0 0 0 16 H20", "M28 16 H35 a8 8 0 0 1 0 16 H28", "M17 24 H31"],
  sleep: ["M8 11 H22 L8 27 H22", "M27 22 H40 L27 38 H40"],
  blind: ["M6 24 C15 11 33 11 42 24 C33 37 15 37 6 24 Z", "M10 39 L38 9"],
  fright: ["!M24 24 m-17 0 a17 17 0 1 0 34 0 a17 17 0 1 0 -34 0", "-M17 19 m-3 0 a3 3 0 1 0 6 0 a3 3 0 1 0 -6 0", "-M31 19 m-3 0 a3 3 0 1 0 6 0 a3 3 0 1 0 -6 0", "-M24 31 m-5 0 a5 6 0 1 0 10 0 a5 6 0 1 0 -10 0"],
  sights: ["M24 24 m-13 0 a13 13 0 1 0 26 0 a13 13 0 1 0 -26 0", "M24 5 V17 M24 31 V43 M5 24 H17 M31 24 H43"],
  wane: ["!M18 7 H30 V23 H39 L24 41 L9 23 H18 Z"],
  helm: ["!M9 30 C9 14 16 8 24 8 C32 8 39 14 39 30 V40 H9 Z", "-M14 22 H34 V27 H26 V40 H22 V27 H14 Z"],
  note: ["M20 34 V11 L36 8 V30", "!M14 35 m-6 0 a6 5 0 1 0 12 0 a6 5 0 1 0 -12 0", "!M30 31 m-6 0 a6 5 0 1 0 12 0 a6 5 0 1 0 -12 0"],
  flask: ["!M19 7 H29 V18 L38 35 C40 39 37 42 33 42 H15 C11 42 8 39 10 35 L19 18 Z"],
  leaf: ["!M39 8 C20 8 9 17 10 34 C27 36 39 26 39 8 Z", "M8 41 L18 28"],
  crown: ["!M8 36 V14 L17 23 L24 10 L31 23 L40 14 V36 Z"],
  horned: ["!M24 20 m-8 0 a8 8 0 1 0 16 0 a8 8 0 1 0 -16 0", "M17 14 L10 5 M31 14 L38 5", "!M11 41 C11 32 17 29 24 29 C31 29 37 32 37 41 Z"],
  winged: ["!M24 12 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0", "!M19 20 H29 L27 40 H21 Z", "!M17 21 L4 11 L8 30 Z", "!M31 21 L44 11 L40 30 Z"],
  let_go: ["!M20 16 H28 V35 L24 42 L20 35 Z", "M13 16 H35", "M24 6 V16", "M9 24 V35 M39 24 V35"],
  sheathe: ["!M23 15 L33 22 L17 43 L7 36 Z", "M21 8 L40 21", "M32 13 L38 5"],
  bare: ["M24 8 L38 13 V24 C38 32 31 38 24 41 C17 38 10 32 10 24 V13 Z", "M7 41 L41 7"],
  flag: ["M14 8 V41", "!M14 9 H37 L31 17 L37 25 H14 Z"],
};

const TINTS = {
  fire: "#b8431d", cold: "#3f86b5", lightning: "#a98a1c", thunder: "#5a5f94",
  radiant: "#b98a2a", necrotic: "#3f3350", poison: "#4a7a34", acid: "#7c8f1f",
  psychic: "#a1477f", force: "#6a4bb0", healing: "#2f8a5a",
};
const STEEL = "#4c5663";
const CLOTH = "#6b5a48";

/** First match wins, so the narrower words come first. */
const WEAPONS = [
  ["crossbow", "bow"], ["bow", "bow"], ["sling", "bow"], ["light blade", "dagger"], ["blade", "sword"],
  ["axe", "axe"], ["pick", "axe"], ["hammer", "hammer"], ["mace", "hammer"], ["flail", "flail"],
  ["spear", "spear"], ["polearm", "spear"], ["staff", "staff"], ["unarmed", "fist"],
];

const ACTIONS = {
  walk: ["boot", "#3f7a52"], run: ["run", "#3f7a52"], shift: ["step", "#3f7a52"], jump: ["leap", "#3f7a52"], climb: ["ladder", "#3f7a52"],
  charge: ["charge", "#8a4a2c"], stand: ["rise", "#3f7a52"], escape: ["step", "#8a4a2c"],
  second_wind: ["breath", "#2f8a5a"], action_point: ["star", "#a9832a"],
  total_defence: ["shield", STEEL], ready: ["clock", STEEL], bull_rush: ["shove", "#8a4a2c"],
  grab: ["claw", "#8a4a2c"], drag: ["haul", "#8a4a2c"], aid_attack: ["hand", CLOTH], aid_defence: ["shield", CLOTH],
  diversion: ["mask", "#6a4b7a"], feint: ["mask", "#6a4b7a"], hide: ["eye", "#3a3f4c"],
  search: ["eye", CLOTH], spot: ["eye", CLOTH], delay: ["clock", CLOTH], end: ["flag", "#7a3030"],
  coup_de_grace: ["axe", "#7a2020"], let_go: ["let_go", CLOTH], drop: ["let_go", CLOTH],
  sheathe: ["sheathe", CLOTH], shield_off: ["bare", STEEL], shield_on: ["shield", CLOTH],
  wield: ["sword", CLOTH], pick_up: ["hand", CLOTH], take_object: ["hand", CLOTH],
  hang_up: ["hand", CLOTH], shed_light: ["sun", CLOTH], cow: ["mask", "#6a4b7a"],
  door: ["door", "#6b4a2a"], force_door: ["shove", "#6b4a2a"], open_lock: ["lock", "#6b4a2a"],
  release_grab: ["hand", CLOTH], stabilise: ["heart", "#2f8a5a"], burn_body: ["flame", "#b8431d"],
};

/** `corner` is a small letter that tells two like pictures apart. */
function svg(glyph, tint, letter, corner) {
  const el = document.createElementNS(NS, "svg");
  el.setAttribute("viewBox", "0 0 48 48");
  el.setAttribute("aria-hidden", "true");
  const add = (tag, attrs) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    el.appendChild(node);
    return node;
  };
  add("rect", { width: 48, height: 48, fill: tint });
  add("path", { d: "M0 0 H48 V20 C30 26 14 26 0 20 Z", fill: "#fff", opacity: 0.12 });
  if (!GLYPHS[glyph]) {
    const text = add("text", { x: 24, y: 33, "text-anchor": "middle", "font-size": 26, "font-weight": 900, "font-family": "Georgia, serif", fill: "#fff3d8" });
    text.textContent = letter;
    return el;
  }
  // Every line twice, wide and dark underneath, so it reads on any colour.
  for (const [colour, extra] of [["#17110d", 4], ["#fff3d8", 0]]) {
    for (const line of GLYPHS[glyph]) {
      if (line[0] === "-") {
        if (!extra) add("path", { d: line.slice(1), fill: "#17110d" });
        continue;
      }
      const solid = line[0] === "!";
      add("path", {
        d: solid ? line.slice(1) : line,
        fill: solid ? colour : "none",
        stroke: colour,
        "stroke-width": (solid ? 1 : 3.4) + extra,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      });
    }
  }
  if (corner) {
    const text = add("text", {
      x: 44, y: 45, "text-anchor": "end", "font-size": 15, "font-weight": 800, "font-family": "Georgia, serif",
      fill: "#fff3d8", stroke: "#17110d", "stroke-width": 4, "paint-order": "stroke",
    });
    text.textContent = corner;
  }
  return el;
}

function weaponGlyph(held, far) {
  const groups = held.map((w) => String(w.group || "").toLowerCase());
  const found = WEAPONS.filter(([word]) => groups.some((g) => g.includes(word))).map(([, glyph]) => glyph);
  if (far) return "bow";
  return found.find((glyph) => glyph !== "bow") || "sword";
}

const BY_DAMAGE = {
  fire: "flame", cold: "flake", lightning: "zigzag", thunder: "waves", radiant: "sun", necrotic: "skull",
  poison: "drop", acid: "drips", psychic: "swirl", force: "orb",
};
/** What else an attack does to whoever it hits, the plainest to draw first. */
const HURTS = [
  ["fall", /\bprone\b/],
  ["sparks", /\b(dazed|stunned|dominated)\b/],
  ["sleep", /\bunconscious\b/],
  ["blind", /\bblind(ed)?\b|\bcannot see\b/],
  ["chain", /\b(immobilized|restrained|slowed)\b/],
  ["blink", /\bteleport/],
  ["hook", /\bpull\b/],
  ["drag", /\b(slide|push)\b/],
  ["heart", /\bregains? .*hit points|healing surge/],
  ["sights", /\bmark(ed)?\b/],
  ["wane", /\bpenalty\b|\bvulnerab/],
  ["shield", /\bbonus to .*(defenses|\bac\b)|\bresist/],
  ["fright", /\bfear\b/],
  ["mask", /\billusion\b/],
  ["ring", /\bzone\b/],
];
/** What a power that is not an attack mostly does. */
const HELPS = [
  ["heart", /\bhealing\b|regains? .*hit points|healing surge/],
  ["blink", /\bteleport/],
  ["gem", /\bconjur/],
  ["stance", /\bstance\b/],
  ["sights", /\bmark(ed)?\b/],
  ["eye", /\binvisib|\bconceal|\bhidden\b|\bstealth\b/],
  ["note", /\bsound\b|\bvoice\b|\bsong\b/],
  ["hook", /\bpull\b/],
  ["drag", /\b(slide|push)\b/],
  ["wane", /\bpenalty\b|\breduced by\b/],
  ["shield", /\bbonus to .*(defenses|\bac\b|fortitude|reflex|will\b)|\bresist/],
  ["sword", /\bbonus to .*(attack|damage) rolls?/],
  ["step", /\bshift|\bfly\b|\bspeed\b|\bmoves?\b/],
  ["ring", /\bzone\b/],
  ["sun", /\bbright light\b|\bsheds? .*light/],
];
/** For a second power that would look like a first, and has nothing better to show. */
const SPARE_ATTACK = ["claw", "axe", "spear", "hammer", "crown"];
const SPARE_HELP = ["helm", "crown", "leaf", "gem", "stance"];

/** Some attacks never roll: they just hurt. One that calls a creature is not itself one. */
export function isAttack(p) {
  const words = (p.keywords || []).map((k) => k.toLowerCase());
  if (words.includes("summoning")) return false;
  return Boolean(p.attack_text || p.damage) || words.includes("implement") || words.includes("weapon");
}

/** Every picture that would suit a power, best first. */
function suits(p, held) {
  const words = (p.keywords || []).map((k) => k.toLowerCase());
  const text = [...words, p.hit_text, p.effect_text].join(" ").toLowerCase();
  const says = (list) => list.filter(([, word]) => word.test(text)).map(([glyph]) => glyph);
  if (words.includes("summoning")) return ["figure", "horned", "winged"];
  if (!isAttack(p)) return [...(p.item ? ["flask"] : []), ...says(HELPS), ...SPARE_HELP];
  const range = String(p.range_text || "").toLowerCase();
  const shape = range.includes("wall") ? "wall" : range.includes("blast") ? "cone" : range.includes("burst") ? "burst"
    : words.includes("weapon") ? weaponGlyph(held, range.startsWith("ranged")) : range.startsWith("melee") ? "claw" : "bolt";
  const hurts = words.filter((w) => w in BY_DAMAGE).map((w) => BY_DAMAGE[w]);
  if (p.basic) return [shape];
  return [...(p.item ? ["flask"] : []), ...hurts, ...says(HURTS), shape, ...SPARE_ATTACK];
}

/**
 * A picture for each power, no two alike while there are pictures left. Dealt in the
 * order given, so hand it the same order every time. Returns `[glyph, shared]` each:
 * `shared` ones want their letter too.
 */
export function dealGlyphs(powers, held = []) {
  const used = new Set(["walk", "run", "shift", "second_wind", "action_point", "end"].map((k) => ACTIONS[k][0]));
  // Basic attacks keep the plain weapon, so they are dealt first.
  const dealt = new Map();
  for (const p of [...powers].sort((a, b) => Number(Boolean(b.basic)) - Number(Boolean(a.basic)))) {
    const all = suits(p, held);
    const glyph = all.find((g) => !used.has(g)) || all[0];
    dealt.set(p, [glyph, used.has(glyph)]);
    used.add(glyph);
  }
  return powers.map((p) => dealt.get(p));
}

export function powerIcon(p, [glyph, shared]) {
  const kind = (p.keywords || []).map((k) => k.toLowerCase()).find((w) => w in TINTS);
  const letter = (p.name || "?")[0].toUpperCase();
  return svg(glyph, TINTS[kind] || (isAttack(p) ? STEEL : CLOTH), letter, shared && letter);
}

export function trayIcon(id) {
  return svg({ attacks: "sword", utility: "leaf", moves: "run", actions: "hand" }[id], CLOTH);
}

export function actionIcon(kind) {
  const [glyph, tint] = ACTIONS[kind] || ["", CLOTH];
  return svg(glyph, tint, (kind[0] || "?").toUpperCase());
}
