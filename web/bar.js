/**
 * The action bar under the 3D table: one icon for each thing the character can do.
 *
 * `entriesOf(state)` sorts what the server sent, and `drawBar` draws it: what a turn is
 * mostly made of is out on the bar, and the rest is in a few trays that open above it.
 * Whether something can be used, and why not, is the server's word every time. What a
 * press does is `app.js`'s business.
 */

import { actionCard, hideCard, powerCard, showCardAbove } from "./card.js";
import { clear, div } from "./dom.js";
import { actionIcon, dealGlyphs, isAttack, powerIcon, trayIcon } from "./icons.js";

/** The bar, left to right: a title, and the tray that ends it. */
const GROUPS = [
  ["attacks", "Attacks", "Other attacks"],
  ["moves", "Move", "Other moves"],
  ["utility", "", "Utility"],
  ["actions", "Actions", "Other actions"],
];
const TURN = [["standard", "Standard"], ["move", "Move"], ["minor", "Minor"]];
/** Not worth an icon each: the bar has better ways, or nobody presses them. */
const LEFT_OUT = new Set(["power", "move", "run", "shift", "jump", "climb", "end", "delay"]);
const MOVES = new Set(["stand", "escape", "mount", "dismount"]);
const FIGHTS = new Set(["charge", "bull_rush", "grab", "drag", "coup_de_grace", "burn_body"]);
const FRONT = new Set(["walk", "second_wind", "action_point", "burn_body"]);
/** These say nothing by their kind alone: what an icon is called with more than one behind it. #2572. */
const SAYS_ITSELF = { drop: "End something early", sustain: "Keep something going" };
const COLUMNS = 6;

/** The open tray, and whose it is. */
let open = null;
let openFor = null;

const sentence = (text) => text[0].toUpperCase() + text.slice(1).replace(/_/g, " ");

/** Shut any open tray. True if there was one. */
export function closeTray() {
  const was = open !== null;
  open = null;
  return was;
}

/** What has no use on this turn whoever is standing where: it needs other gear, or its moment. */
const elsewhere = (p) => !p.available && Boolean(p.waits);

/**
 * Every icon, in bar order. `reason` is why it is grey, or null. `out` is out on the bar
 * and not in the tray of its group. `pick` is what pressing it picks: `{ power }`, a place
 * in the roster; `{ mode }`, a way of moving; or `{ options }`, places in the option list.
 */
export function entriesOf(s, moves) {
  const me = (s.actors || []).find((a) => a.id === s.current) || {};
  const held = (me.mini && me.mini.held) || [];
  // What does nothing in a fight is left out. What is only grey for now never is.
  const kit = (s.roster || []).map((p, power) => ({ p, power })).filter(({ p }) => p.in_fight !== false);
  const glyphs = dealGlyphs(kit.map(({ p }) => p), held);
  const entries = kit.map(({ p, power }, i) => ({
    name: p.name,
    group: isAttack(p) ? "attacks" : "utility",
    // What another power gives for a while is news, and what has to be made ready first is
    // planned for. Neither is put away.
    out: (p.given || p.own_doing || (isAttack(p) && !p.basic && !p.item)) && !elsewhere(p),
    usage: String(p.usage || ""),
    reason: p.available && p.affordable !== false ? null : p.reason || p.cost_note || "not available now",
    icon: () => powerIcon(p, glyphs[i]),
    card: () => powerCard(p),
    power: p,
    pick: { power },
  }));

  const add = (kind, name, text, reason, more) => entries.push({
    name, usage: "", reason,
    group: more.pick.mode || MOVES.has(kind) ? "moves" : FIGHTS.has(kind) ? "attacks" : "actions",
    out: FRONT.has(kind),
    icon: () => actionIcon(kind),
    card: () => actionCard(name, text, reason),
    ...more,
  });
  for (const { name, mode, squares, note, reason } of moves) add(mode, name, note, reason, { squares, pick: { mode } });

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
    const reason = usable.length ? null : options[0].cost_note || "no action left";
    // What one of these is about is only in the choice itself.
    const told = SAYS_ITSELF[kind] && (options.length === 1 ? sentence(options[0].label) : SAYS_ITSELF[kind]);
    // Two ways that cost differently are two sentences.
    const takes = [...new Set(options.map((o) => o.text).filter(Boolean))].join(". Or: ");
    add(kind, label || told || sentence(kind), text || takes, reason, { pick: { options: usable.map((o) => o.index) } });
  }
  for (const b of s.basics || []) {
    if (!kinds.has(b.kind)) add(b.kind, b.label, b.text, b.reason, { pick: { options: [] } });
  }
  // Some heroes fight with nothing but a plain attack. It is not hidden from them.
  if (!entries.some((e) => e.power && e.group === "attacks" && e.out)) {
    for (const e of entries) if (e.power && e.power.basic && !elsewhere(e.power)) e.out = true;
  }
  // By how often they can be used. Never by what is usable now, so an icon keeps its
  // place and its key all fight.
  const often = (e) => (e.power ? ["at-will", "encounter", "recharge", "daily"].findIndex((u) => e.usage.startsWith(u)) : 9);
  return GROUPS.flatMap(([id]) => entries.filter((e) => e.group === id).sort((a, b) => often(a) - often(b)));
}

function iconButton(e, key, { isPicked, busy, onPress, onPeek }) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "bar-icon";
  const usage = e.usage.toLowerCase();
  b.classList.add(usage.startsWith("daily") ? "daily" : /^(encounter|recharge)/.test(usage) ? "encounter" : "at-will");
  b.classList.toggle("grey", Boolean(e.reason));
  b.classList.toggle("picked", isPicked(e));
  // Not `disabled`, which would also kill the hover that says why.
  b.setAttribute("aria-disabled", String(Boolean(e.reason) || busy));
  b.setAttribute("aria-label", e.reason ? `${e.name}: ${e.reason}` : e.name);
  b.appendChild(e.icon());
  if (key) b.appendChild(div("bar-key", String(key)));
  b.addEventListener("mouseenter", () => {
    showCardAbove(e.card(), b);
    onPeek(e);
  });
  b.addEventListener("mouseleave", () => {
    hideCard();
    onPeek(null);
  });
  b.addEventListener("click", (ev) => {
    // A grey one leaves its tray open: the reason is what was asked for.
    if (!e.reason) closeTray();
    // No clicks behind it means the keyboard.
    onPress(e, ev.detail === 0);
  });
  return b;
}

/** The button that opens a tray, and the tray when it is open. */
function tray(id, title, inside, host, options) {
  const hold = div("bar-tray");
  const b = document.createElement("button");
  b.type = "button";
  b.className = "bar-open";
  b.dataset.tray = id;
  const shut = open !== id;
  b.setAttribute("aria-expanded", String(!shut));
  b.classList.toggle("grey", inside.every((e) => e.reason));
  b.classList.toggle("picked", inside.some(options.isPicked));
  b.append(trayIcon(id), div("bar-count", String(inside.length)), div("bar-name", title));
  b.addEventListener("click", () => {
    open = shut ? id : null;
    openFor = options.who;
    hideCard();
    drawBar(host, options);
  });
  hold.appendChild(b);
  if (!shut) {
    const box = div("bar-tray-box");
    box.style.setProperty("--columns", Math.min(COLUMNS, inside.length));
    for (const e of inside) box.appendChild(iconButton(e, 0, options));
    hold.appendChild(box);
  }
  return hold;
}

/** The biggest of four sizes that keeps the bar on one row. Where none does, two rows of
 * the second, so that nobody has to hit a tiny icon for nothing. #2306. */
function fit(host) {
  const strip = host.querySelector(".bar-strip");
  if (!strip) return;
  const foot = (e) => e.offsetTop + e.offsetHeight;
  const oneRow = (step) => {
    host.dataset.fit = step;
    const feet = [...strip.children].map(foot);
    return Math.max(...feet) - Math.min(...feet) < 9;
  };
  if (![0, 1, 2, 3].some(oneRow)) host.dataset.fit = 1;
}

/** The hosts watched already, and how wide each was: a change of height is `fit`'s own. */
const wide = new WeakMap();
const watch = new ResizeObserver((seen) => {
  for (const { target, contentRect } of seen) {
    if (wide.get(target) === contentRect.width) continue;
    wide.set(target, contentRect.width);
    fit(target);
  }
});

/** Whose bar was drawn last, what on it still had something to be done first, and when
 * what the hero has made ready since became so. */
let seen = { who: "", unready: new Set(), since: new Map() };
const STANDS_OUT_MS = 2100;

/** How long ago each was made ready, for those that still stand out for it. The bar is drawn
 * more often than that lasts. #2378. */
function justReady(who, entries) {
  if (seen.who !== who) seen = { who, unready: new Set(), since: new Map() };
  const now = performance.now();
  for (const e of entries) if (!e.reason && seen.unready.has(e.name)) seen.since.set(e.name, now);
  seen.unready = new Set(entries.filter((e) => e.power?.unready).map((e) => e.name));
  return new Map([...seen.since].map(([name, at]) => [name, now - at]).filter(([, ms]) => ms < STANDS_OUT_MS));
}

/**
 * Draw the bar. `choices` is `{ prompt, answers: [{ label, onPick, squares }] }` when there
 * is something to answer first, shown in a row above the icons.
 */
export function drawBar(host, options) {
  const { who, entries, busy, waiting, choices, spent, asks, end, onLight } = options;
  // Drawn while the dice still roll, it knows nothing new.
  const ready = busy ? new Map() : justReady(who, entries);
  if (who !== openFor) closeTray();
  clear(host);
  host.classList.toggle("busy", Boolean(busy));
  if (choices) {
    const row = div("bar-choices");
    if (choices.prompt) row.appendChild(div("bar-prompt", choices.prompt));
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
    if (choices.next) host.appendChild(choices.next);
  }
  const strip = div("bar-strip");
  if (waiting) strip.appendChild(div("bar-waiting", waiting));
  let key = 0;
  for (const [id, title, rest] of GROUPS) {
    const mine = entries.filter((e) => e.group === id);
    if (!mine.length) continue;
    const group = div("bar-group");
    group.appendChild(div("bar-title", title || "\u00a0"));
    const icons = div("bar-icons");
    for (const e of mine.filter((one) => one.out)) {
      key += 1;
      const b = iconButton(e, key < 10 ? key : 0, options);
      if (!e.reason && ready.has(e.name)) {
        b.classList.add("ready");
        b.style.animationDelay = `-${Math.round(ready.get(e.name))}ms`;
      }
      icons.appendChild(b);
    }
    const inside = mine.filter((e) => !e.out);
    if (inside.length) icons.appendChild(tray(id, rest, inside, host, options));
    group.appendChild(icons);
    strip.appendChild(group);
  }
  if (end) {
    const side = div("bar-side");
    const left = div("bar-turn");
    for (const [id, title] of TURN) {
      const one = div("bar-left", title);
      one.classList.toggle("spent", spent.includes(id));
      one.title = spent.includes(id) ? `${title} action used` : `${title} action left`;
      left.appendChild(one);
    }
    const b = document.createElement("button");
    b.type = "button";
    b.className = "bar-end";
    b.disabled = busy;
    b.append(actionIcon("end"), "End turn");
    b.addEventListener("click", end);
    side.append(left, b);
    if (asks) {
      const when = document.createElement("button");
      when.type = "button";
      when.className = "bar-asks";
      when.textContent = "When to ask";
      when.title = "Which powers go off by themselves, which ask, and which stay quiet";
      when.addEventListener("click", asks);
      left.appendChild(when);
    }
    strip.appendChild(side);
  }
  // Under a question there is nothing to press, and an empty box looks broken.
  if (strip.childElementCount) host.appendChild(strip);
  fit(host);
  if (!wide.has(host)) {
    wide.set(host, 0);
    watch.observe(host);
  }
}
