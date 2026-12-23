/**
 * Making a hero, one step at a time, with a pick already made in every one. #1950.
 *
 * The page keeps only what the player picked. Every change sends all of it, and the server
 * answers with every step filled in: the player's picks, and its own for the rest. So
 * nothing is worked out here, and going back costs nothing.
 */

import { clear, div } from "./dom.js";
import { paintMini, recipeFor } from "./minis.js";

/** How many choices to show before asking for the rest. */
const FIRST = 12;

const $ = (id) => document.getElementById(id);
const asked = new URLSearchParams(location.search);

const state = {
  level: Math.min(10, Math.max(1, Number(asked.get("level")) || 1)),
  seed: Number(asked.get("seed") || Math.floor(Math.random() * 1e6)),
  group: asked.get("group") || "",
  answers: {},
  draft: null,
  at: 0,
  name: "",
  groups: [],
  //: Groups of choices whose whole list is showing, and what is typed to narrow one.
  open: new Set(),
  find: {},
  //: The numbers before the last pick, to show what it changed.
  before: null,
  saved: null,
};

/** The last step is the page's own: the server has no question for it. */
const NAME = { key: "name", title: "Name", note: "", groups: [] };
const steps = () => [...state.draft.steps, NAME];

async function call(path, body) {
  const res = await fetch(path, body && {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `${path}: ${res.status}`);
  return res.json();
}

const picks = () => ({ level: state.level, seed: state.seed, group: state.group, answers: state.answers });

let asking = 0;
async function refresh() {
  const mine = ++asking;
  document.body.classList.add("busy");
  try {
    const draft = await call("/api/hero/draft", picks());
    if (mine !== asking) return; // a later pick is already on its way
    state.before = state.draft && new Map(state.draft.hero.numbers);
    state.draft = draft;
    state.answers = draft.answers;
    // The cards are drawn afresh: stay where the player was, on the button they pressed.
    const top = $("step").scrollTop;
    const on = document.activeElement?.dataset?.ref;
    draw();
    $("step").scrollTop = top;
    if (on) document.querySelector(`#groups [data-ref="${CSS.escape(on)}"]`)?.focus({ preventScroll: true });
  } catch (err) {
    say(`That did not work: ${err.message}`);
  } finally {
    if (mine === asking) document.body.classList.remove("busy");
  }
}

function say(text) {
  $("undone").textContent = text;
  $("undone").hidden = !text;
}

/**
 * Put `ref` in one of the group's slots. With several slots it goes in the one the player
 * has not chosen yet, else the one chosen longest ago.
 */
function choose(group, ref) {
  const slots = group.slots;
  if (slots.some((s) => s.picked === ref)) return;
  const at = slots.findIndex((s) => !(s.id in state.answers));
  const left = slots.map((s) => s.picked);
  left.splice(at < 0 ? 0 : at, 1);
  // Mine first and in order, so the next pick replaces the oldest of them.
  const mine = left.filter((r) => slots.some((s) => s.picked === r && s.id in state.answers));
  const kept = [...mine, ref];
  slots.forEach((s, i) => {
    if (kept[i]) state.answers[s.id] = kept[i];
    else delete state.answers[s.id];
  });
  refresh();
}

/** One ability in one place. Whatever had it gives it up. */
function place(group, slot, ref) {
  for (const s of state.draft.steps.flatMap((x) => x.groups).flatMap((g) => g.slots)) {
    if (s.id.startsWith("ability:") && state.answers[s.id] === ref) delete state.answers[s.id];
  }
  state.answers[slot.id] = ref;
  refresh();
}

// ------------------------------------------------------------------ drawing

function emptied(node) {
  clear(node);
  return node;
}

function button(text, className, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = className;
  b.textContent = text;
  b.addEventListener("click", onClick);
  return b;
}

function face(mini, label) {
  const { face: canvas } = paintMini(recipeFor({ side: "pc", id: label, label, role: "", mini }));
  return canvas;
}

function card(group, option) {
  const b = button("", "pick", () => choose(group, option.ref));
  b.dataset.ref = option.ref;
  const on = group.slots.some((s) => s.picked === option.ref);
  b.setAttribute("aria-pressed", String(on));
  if (option.mini) b.append(face(option.mini, option.label));
  const head = div("pick-head", option.label);
  if (group.slots.some((s) => s.suggested === option.ref)) head.append(div("pick-tag", "Suggested"));
  b.append(head);
  if (option.facts) b.append(div("pick-facts", option.facts));
  if (option.text) b.append(div("pick-text", option.text));
  return b;
}

/** Every option of a group once: the suggested, then the rest as sent. A pick stays where it is. */
function listed(group) {
  const seen = new Map();
  for (const s of group.slots) for (const o of s.options) if (!seen.has(o.ref)) seen.set(o.ref, o);
  const rank = (o) => (group.slots.some((s) => s.suggested === o.ref) ? 0 : o.suits ? 1 : 2);
  return [...seen.values()].sort((a, b) => rank(a) - rank(b));
}

function choices(group) {
  const box = div("hero-group");
  const many = group.slots.length;
  const id = group.slots[0].id;
  box.append(div("group-title", many > 1 ? `${group.title}: pick ${many}` : group.title));
  if (group.note) box.append(div("group-note", group.note));
  const all = listed(group);
  const list = div("picks");
  // Classes are few and short, and each has its picture: all of them, always.
  const whole = id.startsWith("class:") || all.length <= FIRST;
  const fill = () => {
    clear(list);
    const word = (state.find[id] || "").toLowerCase();
    const found = word ? all.filter((o) => `${o.label} ${o.facts} ${o.text}`.toLowerCase().includes(word)) : all;
    const shown = whole || state.open.has(id) ? found
      : found.filter((o, i) => i < FIRST || group.slots.some((s) => s.picked === o.ref));
    let warned = false;
    for (const o of shown) {
      if (!o.suits && !warned) {
        warned = true;
        list.append(div("picks-rest", "Allowed, but they use an ability this build is weak in:"));
      }
      list.append(card(group, o));
    }
    if (shown.length < found.length) {
      list.append(button(`Show all ${found.length}`, "more", () => {
        state.open.add(id);
        fill();
      }));
    }
    if (!found.length) list.append(div("picks-rest", "Nothing here has that word in it."));
  };
  if (!whole) {
    const find = document.createElement("input");
    find.type = "search";
    find.placeholder = `Find a word in these ${all.length}`;
    find.setAttribute("aria-label", find.placeholder);
    find.value = state.find[id] || "";
    find.addEventListener("input", () => {
      state.find[id] = find.value;
      fill();
    });
    box.append(find);
  }
  fill();
  box.append(list);
  return box;
}

/** The six numbers, a row each, with the abilities still free to take it. */
function abilities(groups) {
  const box = div("hero-group scores");
  for (const group of groups) {
    const [slot] = group.slots;
    const row = div("score");
    row.append(div("score-value", slot.prompt.match(/\d+/)[0]));
    for (const o of slot.options) {
      const b = button(o.label, "chip", () => place(group, slot, o.ref));
      b.dataset.ref = o.ref;
      b.setAttribute("aria-pressed", String(slot.picked === o.ref));
      row.append(b);
    }
    box.append(row);
  }
  return box;
}

function naming() {
  const box = div("hero-group naming");
  const field = (text, input) => {
    const label = document.createElement("label");
    label.append(text, input);
    box.append(label);
    return input;
  };
  const name = field("What is your hero called?", document.createElement("input"));
  name.id = "hero-name";
  name.maxLength = 40;
  name.value = state.name;
  name.addEventListener("input", () => (state.name = name.value));
  const group = field("Which group do they join?", document.createElement("input"));
  group.id = "hero-group";
  group.maxLength = 40;
  group.value = state.group;
  group.placeholder = "A new name starts a new group";
  group.setAttribute("list", "hero-groups");
  group.addEventListener("input", () => (state.group = group.value));
  const known = document.createElement("datalist");
  known.id = "hero-groups";
  for (const g of state.groups) known.append(new Option(g, g));
  box.append(known);
  if (state.saved) {
    box.append(div("saved", `${state.saved.name} has joined ${state.saved.group}: ${state.saved.heroes.join(", ")}.`));
    box.append(button("Make another", "more", again));
  }
  return box;
}

function again() {
  Object.assign(state, {
    answers: {}, at: 0, name: "", saved: null, draft: null, before: null,
    seed: Math.floor(Math.random() * 1e6), open: new Set(), find: {},
  });
  refresh();
}

function drawHero() {
  const { hero } = state.draft;
  emptied($("hero-mini")).append(face(hero.mini, hero.title));
  $("hero-title").textContent = hero.title;
  const table = emptied($("hero-numbers"));
  for (const [label, value] of hero.numbers) {
    const row = table.insertRow();
    row.insertCell().textContent = label;
    const cell = row.insertCell();
    cell.textContent = value;
    const moved = value - (state.before?.get(label) ?? value);
    if (moved) cell.append(div(moved > 0 ? "up" : "down", `${moved > 0 ? "▲" : "▼"} ${Math.abs(moved)}`));
  }
  $("hero-holds").textContent = hero.holds ? `Holds: ${hero.holds}` : "";
  $("hero-skills").textContent = hero.skills.length ? `Trained in: ${hero.skills.join(", ")}` : "";
}

function draw() {
  const all = steps();
  const now = all[state.at];
  const nav = emptied($("steps"));
  all.forEach((s, i) => {
    const b = button(s.title, i < state.at ? "done" : "", () => go(i));
    if (i === state.at) b.setAttribute("aria-current", "step");
    nav.append(b);
  });
  $("step-title").textContent = now.title;
  $("step-note").textContent = now.note;
  const undone = state.draft.undone;
  say(undone.length ? `That change undid these picks: ${undone.join(", ")}. A new one is suggested for each.` : "");
  const box = emptied($("groups"));
  if (now === all.at(-1)) box.append(naming());
  else if (now.key === "ability") box.append(abilities(now.groups));
  else for (const g of now.groups) box.append(choices(g));
  drawHero();
  $("back").disabled = state.at === 0;
  $("rest").hidden = state.at === all.length - 1;
  $("next").textContent = state.at === all.length - 1 ? "Save this hero" : "Next";
  $("next").disabled = Boolean(state.saved);
}

function go(at) {
  state.at = Math.max(0, Math.min(steps().length - 1, at));
  state.draft.undone = [];
  state.before = null;
  draw();
  $("step").scrollTop = 0;
}

async function save() {
  if (!state.group.trim()) {
    say("Say which group they join first.");
    $("hero-group").focus();
    return;
  }
  $("next").disabled = true; // a second click would save a second hero
  try {
    state.saved = await call("/api/hero", { ...picks(), name: state.name });
    if (!state.groups.includes(state.saved.group)) state.groups.push(state.saved.group);
    draw();
  } catch (err) {
    $("next").disabled = false;
    say(`The hero was not saved: ${err.message}`);
  }
}

$("back").addEventListener("click", () => go(state.at - 1));
$("rest").addEventListener("click", () => go(steps().length - 1));
$("next").addEventListener("click", () => (state.at === steps().length - 1 ? save() : go(state.at + 1)));
$("level").value = state.level;
$("level").addEventListener("change", () => {
  state.level = Math.min(10, Math.max(1, Math.round(Number($("level").value)) || 1));
  $("level").value = state.level;
  refresh();
});

call("/api/party").then((got) => (state.groups = got.names)).catch(() => {});
refresh();
