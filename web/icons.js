/**
 * The pictures on the action bar. Original, and drawn from what a thing does.
 *
 * `powerIcon(power, held)` picks one from the power's own keywords and range and the
 * weapon in hand; `actionIcon(kind)` is for everything that is not a power. Both return
 * an `<svg>`. The colour behind is the kind of damage.
 */

const NS = "http://www.w3.org/2000/svg";

/** Strokes in a 48 box. One starting with "!" is filled in. */
const GLYPHS = {
  sword: ["M36 10 L20 28", "M36 10 L30 10 M36 10 L36 16", "M14 24 L24 34", "M19 29 L11 37"],
  dagger: ["M33 14 L22 26", "M17 23 L25 31", "M21 27 L14 34"],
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
  step: ["M10 24 H32", "M24 15 L33 24 L24 33", "M39 12 V36"],
  charge: ["M8 24 H28", "!M26 11 L42 24 L26 37 Z"],
  star: ["!M24 7 L29 19 L42 20 L32 28 L35 41 L24 34 L13 41 L16 28 L6 20 L19 19 Z"],
  breath: ["M8 18 H29 C37 18 36 8 29 10", "M8 26 H36 C44 26 42 37 35 34", "M8 34 H22 C29 34 27 43 22 41"],
  clock: ["M24 24 m-15 0 a15 15 0 1 0 30 0 a15 15 0 1 0 -30 0", "M24 14 V24 L31 29"],
  claw: ["M18 9 C18 22 15 32 9 39", "M28 9 C28 22 25 32 19 39", "M38 9 C38 22 35 32 29 39"],
  shove: ["M8 24 H29", "M21 15 L30 24 L21 33", "M36 9 V39 M41 9 V39"],
  mask: ["!M8 15 C18 11 30 11 40 15 C41 28 34 37 30 31 C27 26 21 26 18 31 C14 37 7 28 8 15 Z"],
  eye: ["M6 24 C15 11 33 11 42 24 C33 37 15 37 6 24 Z", "!M24 24 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0"],
  hand: ["M12 28 C18 20 24 34 36 20", "M28 18 L37 19 L36 28"],
  figure: ["!M24 13 m-6 0 a6 6 0 1 0 12 0 a6 6 0 1 0 -12 0", "!M11 40 C11 27 16 22 24 22 C32 22 37 27 37 40 Z"],
  gem: ["!M24 7 L37 20 L24 41 L11 20 Z"],
  wall: ["M8 13 H40 V36 H8 Z", "M8 24 H40 M19 13 V24 M30 13 V24 M14 24 V36 M25 24 V36 M35 24 V36"],
  ring: ["M24 24 m-16 0 a16 16 0 1 0 32 0 a16 16 0 1 0 -32 0", "!M24 24 m-5 0 a5 5 0 1 0 10 0 a5 5 0 1 0 -10 0"],
  sun: ["!M24 24 m-7 0 a7 7 0 1 0 14 0 a7 7 0 1 0 -14 0", "M24 7 V11 M24 37 V41 M7 24 H11 M37 24 H41 M12 12 L15 15 M33 33 L36 36 M36 12 L33 15 M15 33 L12 36"],
  stance: ["M24 9 V27", "M12 17 H36", "M24 27 L14 40 M24 27 L34 40"],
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
  walk: ["boot", "#3f7a52"], run: ["run", "#3f7a52"], shift: ["step", "#3f7a52"],
  charge: ["charge", "#8a4a2c"], stand: ["rise", "#3f7a52"], escape: ["step", "#8a4a2c"],
  second_wind: ["breath", "#2f8a5a"], action_point: ["star", "#a9832a"],
  total_defence: ["shield", STEEL], ready: ["clock", STEEL], bull_rush: ["shove", "#8a4a2c"],
  grab: ["claw", "#8a4a2c"], aid_attack: ["hand", CLOTH], aid_defence: ["shield", CLOTH],
  diversion: ["mask", "#6a4b7a"], feint: ["mask", "#6a4b7a"], hide: ["eye", "#3a3f4c"],
  search: ["eye", CLOTH], spot: ["eye", CLOTH], delay: ["clock", CLOTH], end: ["flag", "#7a3030"],
  coup_de_grace: ["axe", "#7a2020"],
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

/** What a power that is not an attack mostly does, by its keywords and then its words. */
const HELPS = [
  ["figure", /\bsummon/],
  ["heart", /\bhealing\b|regains? .*hit points|healing surge/],
  ["swirl", /\bteleport/],
  ["gem", /\bconjur/],
  ["stance", /\bstance\b/],
  ["ring", /\bzone\b/],
  ["shield", /\bbonus to (all |your )*(defenses|ac|fortitude|reflex|will)\b|\bresist\b|\bto all defenses\b/],
  ["eye", /\binvisib|\bconceal|\bhidden\b|\bstealth\b/],
  ["step", /\bshift|\bfly\b|\bspeed\b|\bmoves?\b/],
  ["sword", /\bbonus to (attack|damage|the attack|the damage)|\bbonus to .*attack rolls?/],
  ["sun", /\bbright light\b|\bsheds? .*light/],
];

/** Some attacks never roll: they just hurt. */
export function isAttack(p) {
  return Boolean(p.attack_text || p.damage) || (p.keywords || []).some((k) => /^(implement|weapon)$/i.test(k));
}

export function powerIcon(p, held = []) {
  const words = (p.keywords || []).map((k) => k.toLowerCase());
  const range = String(p.range_text || "").toLowerCase();
  const kind = words.find((w) => w in TINTS);
  const attacks = isAttack(p);
  const letter = (p.name || "?")[0].toUpperCase();
  let glyph;
  if (words.includes("summoning")) glyph = "figure";
  else if (attacks) {
    if (range.includes("wall")) glyph = "wall";
    else if (range.includes("blast")) glyph = "cone";
    else if (range.includes("burst")) glyph = "burst";
    else if (words.includes("implement")) glyph = range.startsWith("melee") ? "claw" : "bolt";
    else glyph = weaponGlyph(held, range.startsWith("ranged"));
  } else {
    const text = [...words, p.effect_text, p.hit_text].join(" ").toLowerCase();
    glyph = (HELPS.find(([, says]) => says.test(text)) || [""])[0];
  }
  return svg(glyph, TINTS[kind] || (attacks ? STEEL : CLOTH), letter, glyph && letter);
}

export function actionIcon(kind) {
  const [glyph, tint] = ACTIONS[kind] || ["", CLOTH];
  return svg(glyph, tint, (kind[0] || "?").toUpperCase());
}
