/**
 * The round cardboard counters laid by a mini's base, one for each thing it is suffering.
 *
 * `countersFor(actor)` says which, and `paintCounter(word)` draws one. The words are the
 * server's; one with no drawing here shows its first letter, so nothing is ever left out.
 */

/** Shown some other way, or not on the board at all. */
const PLAIN = new Set(["prone", "dead", "dying", "removed"]);
/** The left one already says the right ones. */
const COVERS = {
  unconscious: ["helpless"],
  stunned: ["dazed"],
  dominated: ["dazed"],
  restrained: ["immobilized", "slowed"],
  petrified: ["stunned", "dazed"],
  immobilized: ["slowed"],
};
const MOST = 4;

/** At most four words. The last is "+2" and so on when there are more. */
export function countersFor({ conditions = [], effects = [], hp, dead }) {
  if (dead || hp <= 0) return [];
  const covered = new Set(conditions.flatMap((word) => COVERS[word] || []));
  const words = [...new Set(conditions)].filter((word) => !PLAIN.has(word) && !covered.has(word));
  if (effects.some((e) => e.ongoing)) words.unshift("ongoing");
  if (words.length <= MOST) return words;
  return [...words.slice(0, MOST - 1), `+${words.length - MOST + 1}`];
}

function line(c, ...points) {
  c.beginPath();
  for (const [x, y] of points) c.lineTo(x, y);
  c.stroke();
}

function ring(c, x, y, r, from = 0, to = Math.PI * 2) {
  c.beginPath();
  c.arc(x, y, r, from, to);
  c.stroke();
}

/** Each is a colour and a drawing in ink, on a disc 128 across. */
const FACES = {
  marked: ["#e0563f", (c) => {
    ring(c, 64, 64, 22);
    for (const [x, y] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      line(c, [64 + x * 12, 64 + y * 12], [64 + x * 36, 64 + y * 36]);
    }
  }],
  slowed: ["#6fb0e8", (c) => {
    line(c, [42, 34], [86, 34]);
    line(c, [42, 94], [86, 94]);
    line(c, [48, 34], [80, 94]);
    line(c, [80, 34], [48, 94]);
  }],
  immobilized: ["#5f86c9", (c) => {
    ring(c, 64, 36, 8);
    line(c, [64, 44], [64, 96]);
    line(c, [48, 56], [80, 56]);
    ring(c, 64, 66, 30, 0.25, Math.PI - 0.25);
  }],
  dazed: ["#f2cf52", (c) => {
    c.beginPath();
    for (let a = 0; a < Math.PI * 5; a += 0.2) c.lineTo(64 + Math.cos(a) * a * 2.2, 64 + Math.sin(a) * a * 2.2);
    c.stroke();
  }],
  stunned: ["#f19a3e", (c) => {
    c.beginPath();
    for (let i = 0; i < 10; i++) {
      const r = i % 2 ? 15 : 36;
      const a = (i * Math.PI) / 5 - Math.PI / 2;
      c.lineTo(64 + Math.cos(a) * r, 66 + Math.sin(a) * r);
    }
    c.fill();
  }],
  blinded: ["#b9b4aa", (c) => {
    c.beginPath();
    c.moveTo(28, 64);
    c.quadraticCurveTo(64, 28, 100, 64);
    c.quadraticCurveTo(64, 100, 28, 64);
    c.stroke();
    ring(c, 64, 64, 8);
    line(c, [36, 94], [92, 34]);
  }],
  weakened: ["#a9c26a", (c) => {
    line(c, [64, 32], [64, 92]);
    line(c, [42, 70], [64, 94], [86, 70]);
  }],
  restrained: ["#c79a62", (c) => {
    ring(c, 50, 54, 16);
    ring(c, 78, 74, 16);
  }],
  grabbed: ["#cf8f7a", (c) => {
    for (const x of [44, 64, 84]) {
      c.beginPath();
      c.moveTo(x + 8, 32);
      c.quadraticCurveTo(x + 6, 68, x - 10, 96);
      c.stroke();
    }
  }],
  dominated: ["#b07be0", (c) => {
    c.beginPath();
    for (const [x, y] of [[34, 90], [30, 44], [50, 62], [64, 34], [78, 62], [98, 44], [94, 90]]) c.lineTo(x, y);
    c.closePath();
    c.fill();
  }],
  insubstantial: ["#d7e6ee", (c) => {
    c.beginPath();
    c.moveTo(40, 94);
    c.lineTo(40, 58);
    c.arc(64, 58, 24, Math.PI, 0);
    for (const [x, y] of [[88, 94], [76, 82], [64, 94], [52, 82], [40, 94]]) c.lineTo(x, y);
    c.stroke();
    for (const x of [56, 74]) ring(c, x, 58, 2);
  }],
  unconscious: ["#8f9bd0", (c) => line(c, [44, 38], [84, 38], [44, 90], [84, 90])],
  surprised: ["#f7e08a", (c) => {
    line(c, [64, 32], [64, 72]);
    ring(c, 64, 92, 2);
  }],
  ongoing: ["#ef7b5a", (c) => {
    c.beginPath();
    c.moveTo(64, 26);
    c.bezierCurveTo(74, 48, 92, 58, 92, 76);
    c.arc(64, 76, 28, 0, Math.PI);
    c.bezierCurveTo(36, 58, 54, 48, 64, 26);
    c.fill();
  }],
};

/** One counter, as a canvas 128 across. */
export function paintCounter(word) {
  const el = document.createElement("canvas");
  el.width = el.height = 128;
  const c = el.getContext("2d");
  const [colour, draw] = FACES[word] || ["#e9dfc6"];
  c.fillStyle = colour;
  c.fillRect(0, 0, 128, 128);
  c.strokeStyle = c.fillStyle = "#241a14";
  c.lineCap = c.lineJoin = "round";
  c.lineWidth = 8;
  ring(c, 64, 64, 58);
  c.lineWidth = 10;
  if (draw) draw(c);
  else {
    c.font = "900 64px Georgia, serif";
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.fillText(word[0] === "+" ? word : word[0].toUpperCase(), 64, 68);
  }
  return el;
}
