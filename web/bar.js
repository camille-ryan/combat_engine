/**
 * The action bar under the 3D table: one icon for each thing the character can do.
 *
 * `entriesOf(state)` sorts what the server sent into a row, and `drawBar` draws it.
 * Whether something can be used, and why not, is the server's word every time. What a
 * press does is `app.js`'s business.
 */

import { actionCard, hideCard, powerCard, showCardAbove } from "./card.js";
import { clear, div } from "./dom.js";
import { actionIcon, isAttack, powerIcon } from "./icons.js";

const GROUPS = [
  ["standard", "Standard"],
  ["move", "Move"],
  ["minor", "Minor"],
  ["free", "Free"],
  ["react", "On a trigger"],
];
const REACTS = new Set(["immediate_interrupt", "immediate_reaction", "opportunity"]);
/** Not worth an icon each: the bar has better ways, or nobody presses them. */
const LEFT_OUT = new Set(["power", "move", "run", "shift", "end", "delay"]);

/** Seldom worth a turn, so they sit behind "More". */
const RARE = new Set([
  "sheathe", "wield", "load", "drop", "take_object", "search", "spot", "hide", "diversion", "feint",
  "aid_attack", "aid_defence", "touch", "send", "mount", "dismount", "stabilise", "cow", "ally_check",
]);
let more = false;

const groupOf = (cost) => (REACTS.has(cost) ? "react" : GROUPS.some(([id]) => id === cost) ? cost : "free");
const sentence = (text) => text[0].toUpperCase() + text.slice(1).replace(/_/g, " ");

/**
 * Every icon, left to right. `reason` is why it is grey, or null. `pick` is what pressing
 * it picks: `{ power }`, a place in the roster; `{ mode }`, a way of moving; or
 * `{ options }`, places in the option list.
 */
export function entriesOf(s, moves) {
  const me = (s.actors || []).find((a) => a.id === s.current) || {};
  const held = (me.mini && me.mini.held) || [];
  // What does nothing in a fight is left out. What is only grey for now never is.
  const entries = (s.roster || []).map((p, power) => ({ p, power })).filter(({ p }) => p.in_fight !== false).map(({ p, power }) => ({
    name: p.name,
    group: groupOf(p.cost),
    usage: String(p.usage || ""),
    reason: p.available && p.affordable !== false ? null : p.reason || p.cost_note || "not available now",
    icon: () => powerIcon(p, held),
    card: () => powerCard(p),
    power: p,
    pick: { power },
  }));

  for (const { name, mode, squares, note, reason } of moves) {
    entries.push({
      name, group: "move", usage: "", reason,
      icon: () => actionIcon(mode),
      card: () => actionCard(name, note, reason),
      squares,
      pick: { mode },
    });
  }

  // One icon for each kind of action, however many ways there are to take it.
  const kinds = new Map();
  for (const o of s.options || []) {
    if (LEFT_OUT.has(o.kind)) continue;
    if (!kinds.has(o.kind)) kinds.set(o.kind, []);
    kinds.get(o.kind).push(o);
  }
  const words = new Map((s.basics || []).map((b) => [b.kind, b]));
  for (const [kind, options] of kinds) {
    const usable = options.filter((o) => o.affordable !== false);
    const { label, text } = words.get(kind) || {};
    const name = label || sentence(kind);
    const reason = usable.length ? null : options[0].cost_note || "no action left";
    entries.push({
      name, group: groupOf(options[0].cost), usage: "", reason,
      icon: () => actionIcon(kind),
      card: () => actionCard(name, text, reason),
      rare: RARE.has(kind),
      pick: { options: usable.map((o) => o.index) },
    });
  }
  for (const b of s.basics || []) {
    if (kinds.has(b.kind)) continue;
    entries.push({
      name: b.label, group: groupOf(b.cost), usage: "", reason: b.reason,
      icon: () => actionIcon(b.kind),
      card: () => actionCard(b.label, b.text, b.reason),
      pick: { options: [] },
    });
  }
  // Attacks first, by how often they can be used, then the rest. Never by what is usable
  // now, so an icon keeps its place and its key all fight.
  const often = (e) => ["at-will", "encounter", "recharge", "daily"].findIndex((u) => e.usage.startsWith(u));
  const rank = (e) => (e.power ? (isAttack(e.power) ? 0 : 10) + often(e) : 20);
  return GROUPS.flatMap(([id]) => entries.filter((e) => e.group === id).sort((a, b) => rank(a) - rank(b)));
}

function iconButton(e, i, { picked, busy, onPress, onPeek }) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "bar-icon";
  const usage = e.usage.toLowerCase();
  b.classList.add(usage.startsWith("daily") ? "daily" : /^(encounter|recharge)/.test(usage) ? "encounter" : "at-will");
  b.classList.toggle("grey", Boolean(e.reason));
  b.classList.toggle("picked", picked);
  // Not `disabled`, which would also kill the hover that says why.
  b.setAttribute("aria-disabled", String(Boolean(e.reason) || busy));
  b.setAttribute("aria-label", e.reason ? `${e.name}: ${e.reason}` : e.name);
  b.appendChild(e.icon());
  if (i < 9) b.appendChild(div("bar-key", String(i + 1)));
  b.addEventListener("mouseenter", () => {
    showCardAbove(e.card(), b);
    onPeek(e);
  });
  b.addEventListener("mouseleave", () => {
    hideCard();
    onPeek(null);
  });
  // No clicks behind it means the keyboard.
  b.addEventListener("click", (ev) => onPress(e, ev.detail === 0));
  return b;
}

/**
 * Draw the bar. `choices` is `{ prompt, answers: [{ label, onPick, squares }] }` when there
 * is something to answer first, shown in a row above the icons.
 */
export function drawBar(host, options) {
  const { entries, isPicked, busy, waiting, choices, spent, end, onPress, onPeek, onLight } = options;
  clear(host);
  if (choices) {
    const row = div("bar-choices");
    row.appendChild(div("bar-prompt", choices.prompt));
    for (const a of choices.answers) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "bar-choice";
      b.textContent = a.label;
      b.disabled = busy;
      b.addEventListener("click", a.onPick);
      b.addEventListener("mouseenter", () => onLight(a.squares || []));
      b.addEventListener("mouseleave", () => onLight(null));
      row.appendChild(b);
    }
    host.appendChild(row);
  }
  const strip = div("bar-strip");
  if (waiting) strip.appendChild(div("bar-waiting", waiting));
  let shown = 0;
  for (const [id, title] of GROUPS) {
    const mine = entries.filter((e) => e.group === id && (more || !e.rare));
    if (!mine.length) continue;
    const group = div("bar-group");
    const head = div("bar-title", title);
    head.classList.toggle("spent", spent.includes(id));
    group.appendChild(head);
    const icons = div("bar-icons");
    for (const e of mine) {
      icons.appendChild(iconButton(e, shown, { picked: isPicked(e), busy, onPress, onPeek }));
      shown += 1;
    }
    group.appendChild(icons);
    strip.appendChild(group);
  }
  const rare = entries.filter((e) => e.rare).length;
  if (rare) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "bar-more";
    b.textContent = more ? "Less" : `More (${rare})`;
    b.addEventListener("click", () => {
      more = !more;
      drawBar(host, options);
    });
    strip.appendChild(b);
  }
  if (end) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "bar-end";
    b.disabled = busy;
    b.append(actionIcon("end"), "End turn");
    b.addEventListener("click", end);
    strip.appendChild(b);
  }
  host.appendChild(strip);
}
